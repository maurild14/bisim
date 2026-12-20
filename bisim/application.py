"""Application migration authority. Authors can only read a grant and submit a bundle."""

import difflib
import hashlib
import os
import secrets
import stat
import time
from contextlib import contextmanager, suppress
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp

from . import application_plan as plans
from . import application_runtime as runtime
from . import application_store, discovery_reference, rehearsal
from .application_store import audit, identifier, require, save, transaction
from .rehearsal import canonical, fingerprint
from .source import ConfigurationError

CLIENTS = ("cli", "mcp", "codex", "claude")
_CLOSED = ("revoked", "rejected", "expired")
_CHANGED = "Inputs or observations changed. Review a new plan."


def engine():
    modules = (plans, runtime, application_store, discovery_reference, rehearsal)
    paths = [Path(__file__), *(Path(module.__file__) for module in modules)]
    return fingerprint([hashlib.sha256(path.read_bytes()).hexdigest() for path in paths])


_LOADED = engine()


def _current(task):
    require(task["engine"] == _LOADED == engine(), _CHANGED)
    plan = task["plan"]
    require(canonical(plan) == canonical(plans.build(plan["spec"])), _CHANGED)


def _context(task):
    context = plans.context(task["plan"])
    context.update(feedback=None, previous_tree=None)
    if task["attempts"] and task["state"] in ("failed", "open"):
        last = task["attempts"][-1]
        runtime.validate(last["tree"])
        difference = last["result"]["differences"][0]
        # A retry can disclose the approved invariant, never its challenge inputs.
        context.update(
            previous_tree=last["tree"],
            feedback={
                "rule": difference["rule"],
                "files": difference["files"],
                "case": difference["case"] if difference["case"] in runtime.PUBLIC else "private",
            },
        )
    return context


def _receipt(task, digest):
    return fingerprint([task["id"], task["plan"]["base"], digest])


def _verify_result(task, attempt, tree):
    require(
        fingerprint(tree) == attempt["digest"]
        and _receipt(task, attempt["digest"]) == attempt["receipt"],
        _CHANGED,
    )
    require(plans.apply(task["plan"], plans.bundle(task["plan"], tree)) == tree, _CHANGED)
    result = runtime.verify(tree, attempt["first"])
    require(canonical(result) == canonical(attempt["result"]), _CHANGED)
    return result


def _passed(result, plan):
    rows = result["observations"]
    return (
        result["complete"] is True
        and result["verdict"] == "pass"
        and not result["differences"]
        and len(rows) == len(plan["cases"]) > 0
        and {row["case"] for row in rows} == set(plan["cases"])
        and all(
            row["complete"] is True
            and len(row["references"]) == 2
            and row["references"][0] == row["references"][1] == row["target"]
            and row["target"]
            for row in rows
        )
    )


def _check(task, receipt, tree=None):
    _current(task)
    last = task["attempts"][-1]
    require(last["receipt"] == identifier(receipt, 64))
    result = _verify_result(task, last, last["tree"] if tree is None else tree)
    require(_passed(result, task["plan"]), _CHANGED)
    if task["state"] == "accepted":
        require(task["approval"] == fingerprint([task["plan"], last, "reviewer"]), _CHANGED)


def read_tree(folder):
    """Inspect just the SQL payload. Never follow a link or open special files."""
    root = Path(os.path.abspath(folder))
    require(root.resolve(strict=True) == root and stat.S_ISDIR(root.lstat().st_mode))
    tree = {}
    for item in root.iterdir():
        info = item.lstat()
        require(
            item.name in runtime.FILES
            and item.resolve() == item
            and stat.S_ISREG(info.st_mode)
            and not info.st_mode & 0o7111
            and info.st_nlink == 1
            and info.st_size <= 256
        )
        with item.open("rb") as stream:
            if not os.path.samestat(info, os.fstat(stream.fileno())):
                raise ConfigurationError(_CHANGED)
            tree[item.name] = stream.read(257).decode("ascii")
            require(os.fstat(stream.fileno()).st_mode == info.st_mode, _CHANGED)
    runtime.validate(tree)
    return tree


def _export(task, receipt):
    """Integrate the proposed edits into a fresh base, then verify the actual bytes."""
    _check(task, receipt)
    base = plans.base_tree(task["plan"])
    candidate = task["attempts"][-1]["tree"]
    patch = []
    with TemporaryDirectory() as name:
        root = Path(name).resolve()
        for path, content in base.items():
            (root / path).write_bytes(content.encode())
        for change in plans.bundle(task["plan"], candidate)["changes"]:
            path = change["path"]
            new = path not in base
            patch.append(f"diff --git a/{path} b/{path}\n")
            if new:
                patch.append("new file mode 100644\n")
            patch.extend(
                difflib.unified_diff(
                    base.get(path, "").splitlines(True),
                    candidate[path].splitlines(True),
                    "/dev/null" if new else "a/" + path,
                    "b/" + path,
                )
            )
            (root / path).write_bytes(candidate[path].encode())
        integrated = read_tree(root)
        _check(task, receipt, integrated)
    return {"patch": "".join(patch), "digest": fingerprint(integrated)}


def check_integrated(registry, key, folder):
    tree = read_tree(folder)
    with transaction(registry, identifier(key)) as (db, now, task):
        require(task["state"] == "accepted")
        final = task["attempts"][-1]
        _check(task, final["receipt"], tree)
        audit(db, now, task, "integrated", "verifier")
        return {"schema": "application-check/v2", "digest": final["digest"], "verdict": "pass"}


def _authorize(task, token, transport):
    require(task["state"] not in _CLOSED and (task["client"] == "mcp") == (transport == "mcp"))
    _current(task)
    require(
        secrets.compare_digest(task["grant"], token)
        or any(a["grant"] == fingerprint(token) for a in task["attempts"])
    )


def read(registry, token, transport="cli", *, probe=False):
    with transaction(registry, identifier(token, 64)[:32]) as (db, now, task):
        _authorize(task, token, transport)
        if probe:
            return
        require(task["state"] == "open" and secrets.compare_digest(task["grant"], token))
        context = _context(task)
        require(task["disclosure"] == fingerprint(context), _CHANGED)
        audit(db, now, task, "read", "author", destination=task["client"])
        return context


def submit(registry, token, proposal, transport="cli"):
    """Reserve a receipt before execution. The verifier never trusts a client verdict."""
    key = identifier(token, 64)[:32]
    with transaction(registry, key) as (db, now, task):
        _current(task)
        require(task["state"] not in _CLOSED and (task["client"] == "mcp") == (transport == "mcp"))
        tree = plans.apply(task["plan"], proposal)
        digest = fingerprint(tree)
        receipt = _receipt(task, digest)
        response = {"schema": "application-receipt/v2", "receipt": receipt, "digest": digest}
        attempts = task["attempts"]
        for old in attempts:
            if old["grant"] == fingerprint(token):
                require(old["digest"] == digest, "This grant already received another change.")
                return response
        require(task["grant"] == token and task["state"] == "open")
        require(len(attempts) < task["plan"]["max_attempts"])
        for old in attempts:
            if old["digest"] == digest:
                task.update(state="blocked", reason="repeated_proposal")
                audit(db, now, task, "repeated", "policy", outcome="blocked")
                return response
        previous = attempts[-1] if attempts else None
        attempts.append(
            {
                "grant": fingerprint(token),
                "parent": previous and previous["receipt"],
                "first": previous and previous["result"]["differences"][0]["case"],
                "digest": digest,
                "tree": tree,
                "receipt": receipt,
                "result": None,
                "bytes": sum(len(c.get("content", "")) for c in proposal["changes"]),
                "verification_ms": None,
                "started": int(now),
            }
        )
        task.update(state="verifying", reason="checking")
        audit(db, now, task, "submitted", "author")
    _finish(registry, task)
    return response


def _finish(registry, snapshot):
    """Run outside the lock. A competing revocation or changed input wins."""
    last = snapshot["attempts"][-1]
    started = time.monotonic()
    result = runtime.verify(last["tree"], last["first"])
    elapsed = round(1000 * (time.monotonic() - started))
    with transaction(registry, snapshot["id"]) as (db, now, task):
        if task != snapshot:
            return
        _current(task)
        task["attempts"][-1].update(result=result, verification_ms=elapsed)
        if _passed(result, task["plan"]):
            state, reason = "review", "complete"
        elif not result["complete"] or not result["differences"]:
            state, reason = "blocked", "incomplete_evidence"
        elif len(task["attempts"]) >= task["plan"]["max_attempts"]:
            state, reason = "blocked", "attempt_limit"
        else:
            state, reason = "failed", "regression"
        task.update(state=state, reason=reason)
        audit(db, now, task, "verified", "verifier", outcome=reason)


def _status(task, now, providers):
    command = ""
    if task["state"] == "open":
        token = task["grant"]
        command = (
            f"bisim application mcp {token}"
            if task["client"] == "mcp"
            else f"bisim application read {token} --json"
        )
    return {
        **{
            key: task[key]
            for key in (
                "id",
                "client",
                "plan",
                "state",
                "reason",
                "attempts",
                "active_seconds",
                "engine",
            )
        },
        "schema": "application-task/v2",
        "context": _context(task),
        "command": command,
        "can_launch": bool(command and task["client"] in providers and not task["launched"]),
        "remaining_seconds": max(0, task["deadline"] - int(now)),
        "elapsed_seconds": int(task.get("finished", now)) - task["created"],
        "cost": None,
    }


def _activity(task, data):
    if "active_seconds" in data:
        value = data["active_seconds"]
        require(type(value) is int and 0 <= value <= 3600)
        task["active_seconds"] = (task["active_seconds"] or 0) + value


class Applications:
    """Only the authenticated reviewer transport receives this interface."""

    def __init__(self, root, registry, providers=()):
        self.root, self.registry, self.providers = root, registry, providers
        self.preview = None
        self.workspaces = []

    def close(self):
        for path in self.workspaces:
            # A user may have added files in an interactive session.
            with suppress(OSError):
                path.rmdir()

    def dispatch(self, data):
        try:
            return self._dispatch(data)
        except (KeyError, ValueError, TypeError, RecursionError, OSError):
            raise ConfigurationError("Invalid application request or changed inputs.") from None

    def _dispatch(self, data):
        op = data["action"]
        if op == "preview":
            require(set(data) in ({"action", "target", "client"}, {"action", "spec", "client"}))
            require(data["client"] in CLIENTS)
            spec = data["spec"] if "spec" in data else plans.template(data["target"])
            plan = plans.build(spec)
            key = secrets.token_hex(16)
            task = {
                "id": key,
                "plan": plan,
                "engine": engine(),
                "client": data["client"],
                "state": "open",
                "reason": "approved",
                "grant": key + secrets.token_hex(16),
                "attempts": [],
                "active_seconds": None,
                "launched": False,
            }
            context = _context(task)
            task["disclosure"] = fingerprint(context)
            with transaction(self.registry) as (db, now, previous):
                preview = secrets.token_hex(32)
                self.preview = (preview, task, previous and previous["id"], int(now) + 600)
                audit(db, now, task, "preview", destination=task["client"])
            return {"plan": plan, "context": context, "preview": preview}

        if op == "approve":
            require(set(data) <= {"action", "preview", "active_seconds"})
            with transaction(self.registry) as (db, now, previous):
                require(self.preview is not None)
                token, draft, parent, deadline = self.preview
                require(secrets.compare_digest(identifier(data["preview"], 64), token))
                if previous and previous["id"] == draft["id"]:
                    return _status(previous, now, self.providers)
                require(now < deadline and (previous and previous["id"]) == parent)
                require(
                    not previous or previous["state"] in (*_CLOSED, "accepted"),
                    "Finish the open task before approving another.",
                )
                task = dict(draft, created=int(now), deadline=int(now) + draft["plan"]["seconds"])
                _current(task)
                require(task["disclosure"] == fingerprint(_context(task)), _CHANGED)
                _activity(task, data)
                save(db, task)
                audit(db, now, task, "approve", destination=task["client"])
                return _status(task, now, self.providers)

        if op == "status":
            require(set(data) in ({"action"}, {"action", "id"}))
            key = identifier(data["id"]) if "id" in data else None
            with transaction(self.registry, key) as (db, now, task):
                if not task:
                    return None
                if task["state"] != "verifying" or now - task["attempts"][-1]["started"] < 15:
                    return _status(task, now, self.providers)
                _current(task)
            # Safe after process loss. Each execution uses entirely disposable stores.
            _finish(self.registry, task)
            return self.dispatch({"action": "status", "id": task["id"]})

        key = identifier(data["id"])
        extra = set(data) - {"action", "id"}
        with transaction(self.registry, key) as (db, now, task):
            state = task["state"]
            if op in ("reject", "revoke", "cancel"):
                require(state not in (*_CLOSED, "accepted"))
                if op == "reject":
                    require(state in ("failed", "blocked", "review") and extra <= {"receipt"})
                    if extra:
                        require(data["receipt"] == task["attempts"][-1]["receipt"])
                else:
                    require(not extra)
                task.update(
                    state="rejected" if op == "reject" else "revoked", reason=op, finished=int(now)
                )
                audit(db, now, task, op)
                return _status(task, now, self.providers)
            _current(task)
            if op in ("accept", "export"):
                require(extra <= {"receipt", "active_seconds"} and state in ("review", "accepted"))
                if op == "export":
                    require(state == "accepted" and extra == {"receipt"})
                    result = _export(task, data["receipt"])
                    audit(db, now, task, "export", destination="patch")
                    return result
                _check(task, data["receipt"])
                if state != "accepted":
                    _activity(task, data)
                    task.update(
                        state="accepted",
                        reason="reviewed",
                        finished=int(now),
                        approval=fingerprint([task["plan"], task["attempts"][-1], "reviewer"]),
                    )
                    audit(db, now, task, "accept")
                return _status(task, now, self.providers)

            if op == "retry":
                require(state == "failed" and extra <= {"receipt", "active_seconds"})
                last = task["attempts"][-1]
                require(last["receipt"] == data["receipt"])
                _verify_result(task, last, last["tree"])
                _activity(task, data)
                task.update(
                    state="open", reason="retry", grant=key + secrets.token_hex(16), launched=False
                )
                task["disclosure"] = fingerprint(_context(task))
                audit(db, now, task, "retry", destination=task["client"])
                return _status(task, now, self.providers)
            require(state == "open")
            if op == "sample":
                require(task["client"] == "cli" and extra == {"kind"})
                proposal = plans.bundle(task["plan"], runtime.recipe(data["kind"]))
            else:
                require(
                    op == "launch"
                    and not extra
                    and task["client"] in self.providers
                    and task["client"] in ("codex", "claude")
                    and not task["launched"]
                )
                # Reserve before starting anything. A crash leaves an uncertain
                # launch for manual reconciliation, never an automatic retry.
                task.update(launched=True, reason="launch_uncertain")
                audit(
                    db,
                    now,
                    task,
                    "launch_requested",
                    destination=task["client"],
                    outcome="reserved",
                )
        if op == "sample":
            submit(self.registry, task["grant"], proposal)
        else:
            self._launch(task)
        return self.dispatch({"action": "status", "id": key})

    def _launch(self, task):
        from .session import launch_session

        @contextmanager
        def permission():
            with transaction(self.registry, task["id"]) as (_db, _now, current):
                require(current == task)
                _current(current)
                yield

        token = task["grant"]
        prompt = (
            "Use only the approved synthetic SQL context. Do not inspect or edit local files. "
            f"Run bisim application read {token} --json and pipe one JSON bundle to "
            f"bisim application submit {token} --json. Stop at the receipt."
        )
        directory = Path(mkdtemp(prefix="bisim-author-")).resolve()
        self.workspaces.append(directory)
        launch_session(
            self.root,
            task["client"],
            prompt,
            permission=permission,
            application=(directory, self.registry.path.parent.name),
        )
        with transaction(self.registry, task["id"]) as (db, now, current):
            if current == task:
                current["reason"] = "launched"
                audit(db, now, current, "launched", destination=task["client"])
