"""Private transfer receipts. Only the local reviewer can start a writer or export."""

import json
import secrets
from contextlib import contextmanager

from . import transfer_plan as plans
from . import transfer_verify as verifier
from .application_store import identifier
from .rehearsal import canonical, fingerprint
from .source import ConfigurationError
from .transfer_plan import require

_CLOSED = ("accepted", "revoked", "expired")
_LOADED = plans.engine()


def _audit(db, now, task, action, actor="reviewer"):
    attempts = task["attempts"]
    destination = {
        "read": "author",
        "run_requested": task["plan"]["target"],
        "accept_requested": task["plan"]["target"],
        "export_requested": task["plan"]["target"],
        "export": "kit",
    }.get(action, "private")
    outcome = {
        "repeated": "blocked",
        "recheck_failed": "blocked",
        "budget_expired": "expired",
        "interrupted": "interrupted",
        "verified": task["reason"],
    }.get(action, "allowed")
    db.execute(
        """INSERT INTO transfer_audit
            (task,at,actor,action,authorization,proposal,engine,destination,outcome)
            VALUES (?,?,?,?,?,?,?,?,?)""",
        (
            task["id"],
            now,
            actor,
            action,
            fingerprint([task["grant"], task["plan"]["base"]]),
            attempts[-1]["digest"] if attempts else None,
            task["plan"]["engine"],
            destination,
            outcome,
        ),
    )


def _save(db, task):
    db.execute(
        """INSERT INTO transfers(id,created_at,payload,digest) VALUES(?,?,?,?)
                  ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,digest=excluded.digest""",
        (task["id"], task["created"], canonical(task).decode(), fingerprint(task)),
    )


@contextmanager
def _transaction(registry, key=None):
    with registry._transaction() as (db, now):
        if key is None:
            row = db.execute("SELECT * FROM transfers ORDER BY sequence DESC LIMIT 1").fetchone()
            if not row:
                yield db, int(now), None
                return
        else:
            row = db.execute("SELECT * FROM transfers WHERE id=?", (identifier(key),)).fetchone()
        require(row is not None)
        task = json.loads(row["payload"])
        require(task["id"] == row["id"] and fingerprint(task) == row["digest"])
        if task["state"] not in _CLOSED:
            if now >= task["deadline"]:
                task.update(state="expired", reason="budget_expired")
            elif task["state"] == "verifying" and now - task["started"] > 180:
                # Never retry a Docker operation on a passive status read.
                task.update(state="submitted", reason="interrupted")
            if task["state"] in ("expired", "submitted") and fingerprint(task) != row["digest"]:
                _audit(db, now, task, task["reason"], "policy")
                _save(db, task)
                db.commit()
                db.execute("BEGIN IMMEDIATE")
                current = db.execute(
                    "SELECT digest FROM transfers WHERE id=?", (task["id"],)
                ).fetchone()
                require(current and current[0] == fingerprint(task))
        before = fingerprint(task)
        yield db, int(now), task
        if before != fingerprint(task):
            _save(db, task)


def _current(task):
    plan = task["plan"]
    options = {
        k: plan[k] for k in ("target", "mode", "interrupt", "recovery", "pause_ms", "recovery_ms")
    }
    require(plan["engine"] == _LOADED and canonical(plan) == canonical(plans.build(**options)))


def _context(task):
    feedback = None
    if task["state"] in ("failed", "open") and task["attempts"]:
        difference = task["attempts"][-1]["result"]["differences"][0]
        feedback = {"rule": difference["rule"], "stage": difference["stage"]}
    return plans.context(task["plan"], feedback)


def read(registry, token, *, probe=False):
    with _transaction(registry, identifier(token, 64)[:32]) as (db, now, task):
        _current(task)
        require(task["state"] not in ("expired", "revoked"))
        if probe:
            require(
                secrets.compare_digest(token, task["grant"])
                or any(a["grant"] == fingerprint(token) for a in task["attempts"])
            )
            return
        require(task["state"] == "open" and secrets.compare_digest(token, task["grant"]))
        context = _context(task)
        require(fingerprint(context) == task["disclosure"])
        _audit(db, now, task, "read", "author")
        return context


def _receipt(task, digest):
    return fingerprint([task["id"], task["plan"]["base"], digest])


def submit(registry, token, proposal):
    with _transaction(registry, identifier(token, 64)[:32]) as (db, now, task):
        _current(task)
        require(task["state"] not in ("expired", "revoked"))
        try:
            bundle = plans.validate(task["plan"], proposal)
        except (TypeError, ValueError, RecursionError):
            raise ConfigurationError("Invalid transfer bundle.") from None
        digest = fingerprint(bundle)
        receipt = _receipt(task, digest)
        response = {"schema": "transfer-receipt/v2", "receipt": receipt, "digest": digest}
        attempts = task["attempts"]
        for old in attempts:
            if old["grant"] == fingerprint(token):
                require(old["digest"] == digest)
                return response
        require(task["state"] == "open" and secrets.compare_digest(task["grant"], token))
        require(len(attempts) < task["plan"]["max_attempts"])
        if any(a["digest"] == digest for a in attempts):
            task.update(state="blocked", reason="repeated_proposal")
            _audit(db, now, task, "repeated", "policy")
            return response
        attempts.append(
            {
                "bundle": bundle,
                "digest": digest,
                "receipt": receipt,
                "result": None,
                "grant": fingerprint(token),
                "parent": attempts[-1]["receipt"] if attempts else None,
            }
        )
        task.update(state="submitted", reason="awaiting_authorization")
        _audit(db, now, task, "submit", "author")
        return response


def _status(task, now):
    if not task:
        return None
    command = f"bisim transfer read {task['grant']} --json" if task["state"] == "open" else ""
    return {
        "schema": "transfer-task/v2",
        **{k: task[k] for k in ("id", "state", "reason", "plan")},
        "attempts": [{k: v for k, v in a.items() if k != "grant"} for a in task["attempts"]],
        "command": command,
        "context": _context(task),
        "remaining_seconds": max(0, task["deadline"] - now),
    }


def _approved(task):
    last = task["attempts"][-1]
    return fingerprint([task["plan"], last["digest"], last["result"], "local_reviewer"])


def _matches(result, previous, plan, bundle):
    """Reproduce every field except fresh generation IDs and independent timings."""

    def within(value, limit):
        return type(value) is int and 0 <= value <= limit

    def logical(record):
        # Normalize a private copy only after checking all excluded fields.
        row = json.loads(canonical(record))
        proof = row["transfer"]
        require(verifier._complete(proof, plan, bundle))
        identifier(proof["generation"])
        require(row["pause_ms"] == proof["pause_ms"])
        require(within(proof["pause_ms"], plan["pause_ms"]))
        require(within(proof["restore_ms"], plan["recovery_ms"]))
        row.pop("pause_ms")
        proof.pop("pause_ms")
        proof.pop("restore_ms")
        proof.pop("generation")
        for chunk in proof["chunks"]:
            chunk.pop("generation")
        for branch in row["recovery"]:
            require(within(branch.pop("elapsed_ms"), plan["recovery_ms"]))
        return canonical(row)

    return (
        result["verdict"] == previous["verdict"] == "pass"
        and result["recommendation"] == "go"
        and not result["gaps"]
        and not result["differences"]
        and result["reconciled"] == result["total"] > 0
        and len(result["recovery"]) == 2
        and all(b["passed"] and b["lost"] == 0 for b in result["recovery"])
        and logical(result) == logical(previous)
    )


def _kit(task, attempt):
    return {
        "schema": "transfer-kit/v2",
        "plan": task["plan"],
        "digest": attempt["digest"],
        "bundle": attempt["bundle"],
        "patch": plans.patch(attempt["bundle"]),
        "evidence": attempt["result"],
        "reviewer": "local_reviewer",
        "approval": task["approval"],
        "issues": attempt["result"]["gaps"],
        "checklist": [
            "Confirm the authorized synthetic environment and exact digests.",
            "Recheck the source fence, restore and every committed partition.",
            "Repeat reconciliation and recovery through the final write.",
            "Obtain a separate operational decision. Never route traffic with this kit.",
        ],
        "limitations": [
            "Disposable rehearsal only. A snapshot cannot recover subsequent writes.",
            "Reverse replay requires a reversible mapping and complete ordered history.",
        ],
    }


def replay(kit, confirm):
    """An exported receipt is a reproducibility aid, never a source of authority."""
    settings = ("target", "mode", "interrupt", "recovery", "pause_ms", "recovery_ms")
    plan = plans.build(**{key: kit["plan"][key] for key in settings})
    bundle = plans.validate(plan, kit["bundle"])
    previous = kit["evidence"]
    attempt = {"digest": fingerprint(bundle), "bundle": bundle, "result": previous}
    task = {"plan": plan, "attempts": [attempt]}
    task["approval"] = _approved(task)
    require(canonical(kit) == canonical(_kit(task, attempt)))
    if plan["target"] == "postgres" and not confirm:
        raise ConfigurationError("Review the disposable PostgreSQL profile and use --confirm.")
    fresh = verifier.verify(plan, bundle)

    if fresh["verdict"] == "pass":
        require(_matches(fresh, previous, plan, bundle))
    return {**fresh, "state": "unreviewed"}


class Transfers:
    def __init__(self, registry):
        self.registry = registry
        self.preview = None

    def dispatch(self, data):
        try:
            return self._dispatch(data)
        except (KeyError, ValueError, IndexError, TypeError, OSError, RecursionError):
            raise ConfigurationError("Invalid transfer request or unavailable evidence.") from None

    def _dispatch(self, data):
        op = data["action"]
        if op == "preview":
            plan = plans.build(**{k: v for k, v in data.items() if k != "action"})
            key = secrets.token_hex(16)
            task = {
                "plan": plan,
                "id": key,
                "grant": key + secrets.token_hex(16),
                "attempts": [],
                "state": "open",
                "reason": "approved",
            }
            context = _context(task)
            task["disclosure"] = fingerprint(context)
            with _transaction(self.registry) as (db, now, old):
                token = secrets.token_hex(32)
                self.preview = (token, task, old and old["id"], now + 600)
                _audit(db, now, task, "preview")
            return {"preview": token, "context": context, "plan": plan}

        if op == "approve":
            require(set(data) == {"action", "preview"})
            with _transaction(self.registry) as (db, now, old):
                require(self.preview is not None)
                token, draft, parent, expires = self.preview
                require(secrets.compare_digest(token, identifier(data["preview"], 64)))
                if old and old["id"] == draft["id"]:
                    return _status(old, now)
                require(
                    now < expires
                    and parent == (old and old["id"])
                    and (not old or old["state"] in _CLOSED)
                )
                _current(draft)
                task = dict(draft, created=now, deadline=now + draft["plan"]["seconds"])
                _save(db, task)
                _audit(db, now, task, "approve")
                return _status(task, now)

        if op == "status":
            require(set(data) <= {"action", "id"})
            with _transaction(self.registry, identifier(data["id"]) if "id" in data else None) as (
                _,
                now,
                task,
            ):
                return _status(task, now)

        key = identifier(data["id"])
        with _transaction(self.registry, key) as (db, now, task):
            state = task["state"]
            extra = set(data) - {"action", "id"}
            if op == "revoke":
                require(not extra and state not in _CLOSED)
                task.update(state="revoked", reason="revoked")
                _audit(db, now, task, op)
                return _status(task, now)
            _current(task)
            if op == "sample":
                require(state == "open" and extra == {"kind"})
                proposal = plans.recipe(task["plan"], data["kind"])
            else:
                require(extra == {"receipt"} and task["attempts"])
                last = task["attempts"][-1]
                require(
                    last["receipt"]
                    == identifier(data["receipt"], 64)
                    == _receipt(task, last["digest"])
                )
                require(fingerprint(last["bundle"]) == last["digest"])
                if op == "retry":
                    require(state == "failed")
                    task.update(state="open", reason="retry", grant=key + secrets.token_hex(16))
                    task["disclosure"] = fingerprint(_context(task))
                    _audit(db, now, task, op)
                    return _status(task, now)
                require(
                    (op, state)
                    in (("run", "submitted"), ("accept", "review"), ("export", "accepted"))
                )
                if op == "run":
                    task.update(
                        state="verifying",
                        reason="checking",
                        started=now,
                        nonce=secrets.token_hex(16),
                    )
                if op == "export":
                    require(task["approval"] == _approved(task))
                _audit(db, now, task, op + "_requested")
        if op == "sample":
            submit(self.registry, task["grant"], proposal)
            return self.dispatch({"action": "status", "id": key})

        # Do not hold a registry lock while invoking a runner. Revocation and
        # expiry win even if a writer finishes successfully after cancellation.
        result = verifier.verify(task["plan"], last["bundle"])
        with _transaction(self.registry, key) as (db, now, current):
            require(current == task)
            _current(current)
            attempt = current["attempts"][-1]
            if op == "run":
                attempt["result"] = result
                retryable = (
                    result["verdict"] == "regression"
                    and not set(result["gaps"]) - {"post_load_checks_withheld"}
                    and len(task["attempts"]) < task["plan"]["max_attempts"]
                )
                state = (
                    "review"
                    if result["verdict"] == "pass"
                    else "failed"
                    if retryable
                    else "blocked"
                )
                current.update(state=state, reason=result["reason"])
                _audit(db, now, current, "verified", "verifier")
            elif op == "accept":
                if _matches(result, attempt["result"], current["plan"], attempt["bundle"]):
                    current.update(state="accepted", reason="reviewed", approval=_approved(current))
                    _audit(db, now, current, "accepted")
                else:
                    current.update(state="blocked", reason="recheck_failed")
                    _audit(db, now, current, "recheck_failed", "verifier")
            else:
                require(_matches(result, attempt["result"], current["plan"], attempt["bundle"]))
                _audit(db, now, current, "export")
                return _kit(current, attempt)
            return _status(current, now)
