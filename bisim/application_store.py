"""Project-local authority and evidence for one bounded operation per application task."""

import json
import re
import secrets
from contextlib import contextmanager

from .registry import RegistryError
from .rehearsal import canonical, fingerprint
from .source import ConfigurationError


def require(condition, message="Application task unavailable. Review the current authorization."):
    if not condition:
        raise ConfigurationError(message)


def identifier(value, size=32):
    require(isinstance(value, str) and re.fullmatch(f"[0-9a-f]{{{size}}}", value))
    return value


def audit(db, now, task, action, actor="reviewer", *, outcome="allowed", destination="private"):
    attempt = task["attempts"][-1] if task["attempts"] else None
    inputs = [task["plan"], task["client"], attempt and attempt["digest"]]
    db.execute(
        "INSERT INTO application_audit VALUES(?,?,?,?,?,?,?,?,?)",
        (
            task["id"],
            now,
            actor,
            action,
            destination,
            outcome,
            fingerprint(task["grant"]),
            fingerprint(inputs),
            task["engine"],
        ),
    )


def latest(db):
    return db.execute("SELECT id FROM applications ORDER BY sequence DESC LIMIT 1").fetchone()


def save(db, task):
    db.execute(
        """INSERT INTO applications(id,created_at,payload,digest) VALUES(?,?,?,?)
           ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,digest=excluded.digest""",
        (task["id"], task["created"], canonical(task).decode(), fingerprint(task)),
    )


@contextmanager
def transaction(registry, key=None):
    """Commit policy changes even if the requested operation is denied afterwards."""
    with registry._transaction() as (db, now):
        if key is None:
            row = latest(db)
            if row is None:
                yield db, now, None
                return
            key = row[0]
        row = db.execute(
            "SELECT payload,digest FROM applications WHERE id=?", (identifier(key),)
        ).fetchone()
        require(row is not None)
        task = json.loads(row["payload"])
        if task["id"] != key or not secrets.compare_digest(fingerprint(task), row["digest"]):
            raise RegistryError("Application record changed. Start a new review.")
        if task["state"] in ("open", "failed", "verifying") and now >= task["deadline"]:
            task.update(state="expired", reason="budget_expired")
            audit(db, now, task, "expired", "policy")
            save(db, task)
            db.commit()
            db.execute("BEGIN IMMEDIATE")
            # A competing writer may have won the lock after expiry.
            current = db.execute("SELECT digest FROM applications WHERE id=?", (key,)).fetchone()
            require(current and current[0] == fingerprint(task))
        before = fingerprint(task)
        yield db, now, task
        if before != fingerprint(task):
            save(db, task)


def history(registry, key):
    with registry._transaction() as (db, _):
        return [
            dict(row)
            for row in db.execute(
                "SELECT * FROM application_audit WHERE task=? ORDER BY rowid", (identifier(key),)
            )
        ]
