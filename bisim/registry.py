"""Durable local queue for one authorized project and its sanitized results."""

import hashlib
import json
import os
import secrets
import sqlite3
import stat
import time
from contextlib import closing, contextmanager
from pathlib import Path
from threading import Event, Thread

from . import __version__

EVIDENCE_TTL = 7 * 86400
METADATA_TTL = 30 * 86400
LEASE_TTL = 15


class RegistryError(RuntimeError):
    """A registry failure safe to present without exposing private inputs."""


_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    sequence INTEGER PRIMARY KEY,
    id TEXT UNIQUE NOT NULL,
    request_hash BLOB UNIQUE,
    parent_id TEXT REFERENCES runs(id),
    plan TEXT NOT NULL,
    state TEXT NOT NULL,
    stage TEXT NOT NULL,
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    result TEXT,
    exit_code INTEGER,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    started_at REAL,
    finished_at REAL
);
CREATE UNIQUE INDEX IF NOT EXISTS active_run ON runs(state) WHERE state = 'running';
CREATE INDEX IF NOT EXISTS queue ON runs(sequence) WHERE state = 'queued';
CREATE TABLE IF NOT EXISTS agent_runs (
    id TEXT PRIMARY KEY REFERENCES runs(id),
    owner TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS by_owner ON agent_runs(owner);
CREATE TABLE IF NOT EXISTS workers (
    owner TEXT PRIMARY KEY,
    grant_id TEXT NOT NULL,
    token TEXT NOT NULL,
    renewed REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    run_id TEXT REFERENCES runs(id),
    sequence INTEGER,
    stage TEXT NOT NULL,
    PRIMARY KEY(run_id, sequence)
);
CREATE TABLE IF NOT EXISTS retention (
    run_id TEXT PRIMARY KEY REFERENCES runs(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS repairs (
    run_id TEXT REFERENCES runs(id) ON DELETE CASCADE,
    flow TEXT NOT NULL,
    attempts TEXT NOT NULL,
    PRIMARY KEY(run_id, flow)
);
CREATE TABLE IF NOT EXISTS repair_retention (
    run_id TEXT NOT NULL,
    flow TEXT NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY(run_id, flow),
    FOREIGN KEY(run_id, flow) REFERENCES repairs(run_id, flow) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS repair_age ON repair_retention(created_at);
CREATE TABLE IF NOT EXISTS applications (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT UNIQUE NOT NULL,
    created_at REAL NOT NULL,
    payload TEXT NOT NULL,
    digest TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS application_age ON applications(created_at);
CREATE TABLE IF NOT EXISTS application_audit (
    task TEXT NOT NULL, at REAL NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL,
    destination TEXT NOT NULL, outcome TEXT NOT NULL, grant_hash TEXT NOT NULL,
    inputs TEXT NOT NULL, engine TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS application_events ON application_audit(task, at);
CREATE INDEX IF NOT EXISTS application_audit_age ON application_audit(at);
CREATE TABLE IF NOT EXISTS transfers (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT UNIQUE NOT NULL,
    created_at REAL NOT NULL,
    payload TEXT NOT NULL,
    digest TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS transfer_age ON transfers(created_at);
CREATE TABLE IF NOT EXISTS transfer_audit (
    task TEXT NOT NULL, at REAL NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL,
    authorization TEXT NOT NULL, proposal TEXT, engine TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS transfer_audit_age ON transfer_audit(at);
CREATE TRIGGER IF NOT EXISTS remove_proposals AFTER UPDATE OF state ON runs
WHEN NEW.state = 'purged'
BEGIN
    DELETE FROM repairs WHERE run_id=NEW.id;
END;
CREATE TABLE IF NOT EXISTS migrations (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT UNIQUE NOT NULL,
    created_at REAL NOT NULL,
    run_id TEXT UNIQUE REFERENCES runs(id) ON DELETE CASCADE,
    payload TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS remove_migration AFTER UPDATE OF state ON runs
WHEN NEW.state = 'purged'
BEGIN
    DELETE FROM migrations WHERE run_id=NEW.id;
END;
CREATE TABLE IF NOT EXISTS runner_leases (
    token TEXT PRIMARY KEY,
    run_id TEXT UNIQUE REFERENCES runs(id) ON DELETE SET NULL,
    renewed REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS completed ON runs(finished_at) WHERE finished_at IS NOT NULL;
CREATE TABLE IF NOT EXISTS audit (
    run_id TEXT REFERENCES runs(id) ON DELETE CASCADE,
    at REAL NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    destination TEXT NOT NULL,
    outcome TEXT NOT NULL,
    engine TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS audit_by_run ON audit(run_id, at);
CREATE TRIGGER IF NOT EXISTS run_registered AFTER INSERT ON runs
BEGIN
    INSERT INTO events VALUES (NEW.id, 1, NEW.stage);
END;
CREATE TRIGGER IF NOT EXISTS stage_changed AFTER UPDATE OF stage ON runs
WHEN NEW.stage != OLD.stage
BEGIN
    INSERT INTO events SELECT NEW.id, coalesce(max(sequence), 0) + 1, NEW.stage
        FROM events WHERE run_id = NEW.id;
END;
CREATE TRIGGER IF NOT EXISTS audit_state AFTER UPDATE OF state ON runs
WHEN NEW.state != OLD.state
BEGIN
    INSERT INTO audit VALUES (
        NEW.id, NEW.updated_at,
        CASE WHEN NEW.stage IN ('interrupted', 'expired') THEN 'policy'
             WHEN NEW.state = 'purged' THEN 'cli' ELSE 'worker' END,
        CASE WHEN NEW.stage IN ('interrupted', 'expired') THEN NEW.stage ELSE NEW.state END,
        'private', NEW.state, bisim_version()
    );
END;
"""


def _encode(value: dict) -> str:
    if not isinstance(value, dict):
        raise RegistryError("Expected a JSON object.")
    try:
        return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))
    except (TypeError, ValueError, RecursionError):
        raise RegistryError("Invalid JSON record.") from None


def _decode(row: sqlite3.Row) -> dict:
    record = dict(row)
    del record["sequence"], record["request_hash"]
    record["cancel_requested"] = bool(record["cancel_requested"])
    try:
        record["plan"] = json.loads(record["plan"])
        if record["result"] is not None:
            record["result"] = json.loads(record["result"])
    except (ValueError, TypeError, RecursionError):
        raise RegistryError("Invalid record in the private registry.") from None
    return record


def _get(db: sqlite3.Connection, run_id: str) -> dict:
    row = db.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
    if row is None:
        raise RegistryError("Run not found in this project.")
    return _decode(row)


def _record(db, now, run_id, actor, action):
    destination = "private"
    if action == "read":
        destination = actor
    elif action == "export":
        destination = "file"
    outcome = "denied" if action == "deny" else "allowed"
    db.execute(
        "INSERT INTO audit VALUES (?,?,?,?,?,?,?)",
        (run_id, now, actor, action, destination, outcome, __version__),
    )


def _retire(db: sqlite3.Connection, now: float) -> None:
    db.execute("DELETE FROM transfers WHERE created_at <= ?", (now - EVIDENCE_TTL,))
    db.execute("DELETE FROM transfer_audit WHERE at <= ?", (now - METADATA_TTL,))
    db.execute("DELETE FROM applications WHERE created_at <= ?", (now - EVIDENCE_TTL,))
    db.execute("DELETE FROM application_audit WHERE at <= ?", (now - METADATA_TTL,))
    # A new proposal can belong to a legacy comparison with no automatic expiry.
    db.execute(
        """DELETE FROM repairs WHERE (run_id,flow) IN
           (SELECT run_id,flow FROM repair_retention WHERE created_at <= ?)""",
        (now - EVIDENCE_TTL,),
    )
    # A later verification cannot renew an older proposal or the reverse.
    db.execute("DELETE FROM migrations WHERE created_at <= ?", (now - EVIDENCE_TTL,))
    # Legacy records predate the automatic policy and were promised manual
    # retention. Only records registered under the new policy opt in.
    db.execute(
        """UPDATE runs SET state='purged', stage='expired', result=NULL,
           updated_at=?, exit_code=2
           WHERE finished_at <= ? AND state!='purged' AND id IN (SELECT run_id FROM retention)""",
        (now, now - EVIDENCE_TTL),
    )
    expired = db.execute(
        """SELECT id FROM runs WHERE finished_at <= ? AND id IN (SELECT run_id FROM retention)""",
        (now - METADATA_TTL,),
    ).fetchall()
    for (key,) in expired:
        # Preserve the child's decision after its older parent has aged out.
        db.execute("UPDATE runs SET parent_id=NULL WHERE parent_id=?", (key,))
        db.execute("DELETE FROM agent_runs WHERE id=?", (key,))
        db.execute("DELETE FROM events WHERE run_id=?", (key,))
        db.execute("DELETE FROM runs WHERE id=?", (key,))
    db.execute("DELETE FROM audit WHERE at <= ?", (now - METADATA_TTL,))


def _status(db, run_id: str, after: int) -> tuple[dict, list[dict]]:
    if type(after) is not int or not 0 <= after < 2**53:
        raise RegistryError("Expected a valid event sequence.")
    row = _get(db, run_id)
    events = db.execute(
        """SELECT sequence, stage FROM events WHERE run_id = ? AND sequence > ?
           ORDER BY sequence LIMIT 16""",
        (run_id, after),
    )
    return row, [dict(event) for event in events]


def _interrupt_abandoned(db, now):
    stale = db.execute(
        """SELECT id, cancel_requested, result FROM runs LEFT JOIN runner_leases ON run_id=id
           WHERE state IN ('running','queued') AND
           ((renewed IS NULL AND updated_at<=?) OR renewed<=?)""",
        (now - 15 * 60, now - LEASE_TTL),
    ).fetchall()
    for key, cancelled, result in stale:
        if result is not None:
            # A checkpoint contains only completed cases. It can retain a
            # confirmed regression, never turn an unfinished run into a pass.
            partial = _get(db, key)["result"]
            partial["reason"] = "interrupted"
            if partial.get("verdict") != "regression":
                partial["verdict"] = "inconclusive"
            result = _encode(partial)
        db.execute(
            """UPDATE runs SET state=?, stage='interrupted', result=?, exit_code=?,
               updated_at=?, finished_at=? WHERE id=?""",
            ("cancelled" if cancelled else "error", result, 5 if cancelled else 4, now, now, key),
        )


def _enqueue(db, now, encoded, actor, key=None, parent_id=None, owner=None):
    run_id = secrets.token_hex(16)
    db.execute(
        """INSERT INTO runs
           (id, request_hash, parent_id, plan, state, stage, created_at, updated_at)
           VALUES (?, ?, ?, ?, 'queued', 'queued', ?, ?)""",
        (run_id, key, parent_id, encoded, now, now),
    )
    if owner is not None:
        db.execute("INSERT INTO agent_runs VALUES (?, ?)", (run_id, owner))
    db.execute("INSERT INTO retention VALUES (?)", (run_id,))
    _record(db, now, run_id, actor, "queued")
    return _get(db, run_id)


class Registry:
    """Use a private directory created and authorized by the coordinator.

    Waiting registrations renew through polling. Active coordinators use
    a distinct heartbeat, including during long browser operations.
    Expired IDs are terminal. A retry always registers a fresh, linked run.
    """

    def __init__(self, directory: Path):
        self.path = directory / "runs.sqlite3"
        try:
            self.path.touch(mode=0o600, exist_ok=False)
        except FileExistsError:
            pass
        except OSError:
            raise RegistryError("Cannot create the private registry.") from None
        try:
            info = self.path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise RegistryError("Expected a private registry file.")
            if os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & 0o077):
                raise RegistryError("Restrict registry access to the current user.")
            with closing(sqlite3.connect(self.path)) as db:
                db.executescript(_SCHEMA)
                # Backfill pre-policy proposals once, without changing legacy run retention.
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    columns = {row[1] for row in db.execute("PRAGMA table_info(transfer_audit)")}
                    for column in ("destination", "outcome"):
                        if column not in columns:
                            db.execute(
                                f"ALTER TABLE transfer_audit ADD COLUMN {column} TEXT NOT NULL DEFAULT 'unknown'"
                            )
                    for run_id, flow, payload in db.execute(
                        """SELECT r.run_id,r.flow,r.attempts FROM repairs r
                           LEFT JOIN repair_retention p USING(run_id,flow)
                           WHERE p.run_id IS NULL"""
                    ).fetchall():
                        entries = json.loads(payload)
                        created = entries[0].get("created", 0) if entries else 0
                        db.execute(
                            "INSERT OR IGNORE INTO repair_retention VALUES(?,?,?)",
                            (run_id, flow, created),
                        )
        except (
            sqlite3.Error,
            OSError,
            ValueError,
            TypeError,
            IndexError,
            KeyError,
            AttributeError,
        ):
            raise RegistryError("Cannot open the private registry.") from None

    @contextmanager
    def _transaction(self):
        # Take the write lock before inspecting the queue or a cancellation.
        # No connection or lock survives the individual registry operation.
        try:
            with closing(sqlite3.connect(self.path)) as db, db:
                db.row_factory = sqlite3.Row
                db.create_function("bisim_version", 0, lambda: __version__)
                db.execute("PRAGMA foreign_keys = ON")
                db.execute("PRAGMA secure_delete = ON")
                db.execute("BEGIN IMMEDIATE")
                now = time.time()
                _retire(db, now)
                _interrupt_abandoned(db, now)
                if db.total_changes:
                    # A subsequent unavailable-ID or denied request must not
                    # roll back the expiration which made that resource absent.
                    db.commit()
                    db.execute("BEGIN IMMEDIATE")
                    now = time.time()
                yield db, now
        except (sqlite3.Error, UnicodeError):
            raise RegistryError("Cannot access the private registry.") from None

    def register(
        self,
        plan: dict,
        request_id: str | None = None,
        parent_id: str | None = None,
        *,
        owner: str | None = None,
        grant: str | None = None,
        actor: str = "cli",
    ) -> tuple[dict, bool]:
        if actor not in ("cli", "viewer"):
            raise RegistryError("Unknown registration source.")
        if owner is not None:
            actor = "mcp"
        encoded = _encode(plan)
        with self._transaction() as (db, now):
            key = None
            if request_id is not None:
                if not isinstance(request_id, str) or not request_id.strip():
                    raise RegistryError("Expected a nonempty request key.")
                prefix = b"" if owner is None else b"agent\0" + owner.encode() + b"\0"
                key = hashlib.sha256(prefix + request_id.encode()).digest()
                row = db.execute("SELECT * FROM runs WHERE request_hash = ?", (key,)).fetchone()
                if row is not None:
                    if owner is not None:
                        self._require_owner(db, row["id"], owner)
                    if row["plan"] != encoded or row["parent_id"] != parent_id:
                        raise RegistryError("Request key already used for a different comparison.")
                    _record(db, now, row["id"], actor, "retry")
                    return _decode(row), False
            if grant is not None and not self._ready(db, owner, grant, now):
                raise RegistryError("Start bisim worker for this client in another terminal.")
            if parent_id is not None:
                if owner is not None:
                    self._require_owner(db, parent_id, owner)
                _get(db, parent_id)
            return _enqueue(db, now, encoded, actor, key, parent_id, owner), True

    @contextmanager
    def migration(self, plan_id=None, *, run_id=None):
        """Reserve one plan and its verification atomically across local processes.

        Without an ID, read the latest plan for the project. The increasing
        generation invalidates stale previews even after a plan is purged.
        """
        with self._transaction() as (db, now):
            generation = db.execute(
                "SELECT coalesce(max(seq), 0) FROM sqlite_sequence WHERE name='migrations'"
            ).fetchone()[0]
            if run_id is not None:
                row = db.execute("SELECT * FROM migrations WHERE run_id=?", (run_id,)).fetchone()
            elif plan_id is not None:
                row = db.execute("SELECT * FROM migrations WHERE id=?", (plan_id,)).fetchone()
            else:
                row = db.execute(
                    "SELECT * FROM migrations WHERE sequence=?", (generation,)
                ).fetchone()
            if row is None and (plan_id is not None or run_id is not None):
                raise RegistryError("Migration unavailable or expired in this project.")
            item = json.loads(row["payload"]) if row else {}
            linked = _get(db, row["run_id"]) if row and row["run_id"] else None

            def enqueue(plan):
                nonlocal linked
                if linked or not row:
                    raise RegistryError("Expected an approved migration without a run.")
                linked = _enqueue(db, now, _encode(plan), "viewer")
                return linked

            def audit(action, actor="viewer"):
                key = linked["id"] if linked and item["id"] == row["id"] else None
                _record(db, now, key, actor, action)

            yield item, linked, generation, enqueue, audit
            if item and (not row or item["id"] != row["id"]):
                db.execute(
                    "INSERT INTO migrations(id,created_at,payload) VALUES(?,?,?)",
                    (item["id"], now, _encode(item)),
                )
            elif row and (_encode(item) != row["payload"] or (linked and not row["run_id"])):
                db.execute(
                    "UPDATE migrations SET run_id=?, payload=? WHERE id=?",
                    (linked["id"] if linked else None, _encode(item), row["id"]),
                )

    @contextmanager
    def repair_history(self, run_id: str, flow: str):
        """Serialize authorization, budget reservation and review across viewers.

        Only the local repair controller uses this private record. Keep the
        bounded proposal payload out of all run reports, exports and MCP.
        """
        with self._transaction() as (db, now):
            row = _get(db, run_id)
            if row["state"] != "finished" or row["exit_code"] != 1:
                raise RegistryError("Repair requires a completed regression.")
            record = db.execute(
                "SELECT attempts FROM repairs WHERE run_id=? AND flow=?", (run_id, flow)
            ).fetchone()
            original = record[0] if record else "[]"
            attempts = json.loads(original)

            def audit(action, provider, actor="viewer"):
                target = {
                    "repair_applied": "worktree",
                    "repair_conflict": "worktree",
                    "task_read": provider,
                    "session_opened": provider,
                    "launch_failed": provider,
                }.get(action, "private")
                outcome = "blocked" if action in ("repair_conflict", "launch_failed") else "allowed"
                db.execute(
                    "INSERT INTO audit VALUES (?,?,?,?,?,?,?)",
                    (run_id, now, actor, action, target, outcome, __version__),
                )

            yield row, attempts, now, audit, lambda key: _get(db, key)
            changed = json.dumps(attempts, separators=(",", ":"), allow_nan=False)
            if changed != original:
                db.execute(
                    """INSERT INTO repairs VALUES(?,?,?) ON CONFLICT(run_id,flow)
                       DO UPDATE SET attempts=excluded.attempts""",
                    (run_id, flow, changed),
                )
                db.execute(
                    "INSERT OR IGNORE INTO repair_retention VALUES(?,?,?)",
                    (run_id, flow, now),
                )

    @staticmethod
    def _require_owner(db, run_id: str, owner: str) -> None:
        if not db.execute(
            "SELECT 1 FROM agent_runs WHERE id = ? AND owner = ?", (run_id, owner)
        ).fetchone():
            raise RegistryError("Run unavailable to this connection.")

    def owned_runs(self, owner: str) -> list[dict]:
        with self._transaction() as (db, _):
            rows = db.execute(
                """SELECT runs.* FROM runs JOIN agent_runs USING(id)
                   WHERE owner = ? ORDER BY sequence DESC LIMIT 10""",
                (owner,),
            ).fetchall()
        return [_decode(row) for row in rows]

    @staticmethod
    def _ready(db, owner, grant, now):
        return (
            db.execute(
                "SELECT 1 FROM workers WHERE owner=? AND grant_id=? AND renewed>?",
                (owner, grant, now - 10),
            ).fetchone()
            is not None
        )

    def worker_ready(self, owner: str, grant: str) -> bool:
        with self._transaction() as (db, now):
            return self._ready(db, owner, grant, now)

    @staticmethod
    def _cancel_pending(db, owner, now):
        db.execute(
            """UPDATE runs SET state='cancelled',stage='cancelled',cancel_requested=1,
               exit_code=5,updated_at=?,finished_at=? WHERE state='queued' AND
               id IN (SELECT id FROM agent_runs WHERE owner=?)""",
            (now, now, owner),
        )

    def poll_worker(self, owner: str, grant: str, token: str) -> str | None:
        """Renew one foreground worker and find its oldest pending job."""
        with self._transaction() as (db, now):
            worker = db.execute("SELECT * FROM workers WHERE owner=?", (owner,)).fetchone()
            if not worker or worker["renewed"] <= now - 10:
                # Never start abandoned writes on a fresh worker.
                self._cancel_pending(db, owner, now)
                db.execute(
                    "INSERT OR REPLACE INTO workers VALUES(?,?,?,?)", (owner, grant, token, now)
                )
            elif worker["token"] != token or worker["grant_id"] != grant:
                raise RegistryError("A project worker is already active for this client.")
            elif worker["renewed"] <= now - 2:
                db.execute("UPDATE workers SET renewed=? WHERE owner=?", (now, owner))
                db.execute(
                    """UPDATE runs SET updated_at=? WHERE state='queued' AND updated_at<=?
                       AND id IN (SELECT id FROM agent_runs WHERE owner=?)""",
                    (now, now - 60, owner),
                )
            row = db.execute(
                """SELECT runs.id FROM runs JOIN agent_runs USING(id)
                   WHERE owner=? AND state='queued' ORDER BY sequence LIMIT 1""",
                (owner,),
            ).fetchone()
            return row["id"] if row else None

    def stop_worker(self, owner: str, token: str) -> None:
        with self._transaction() as (db, now):
            removed = db.execute("DELETE FROM workers WHERE owner=? AND token=?", (owner, token))
            if removed.rowcount:
                self._cancel_pending(db, owner, now)

    def owned_run(self, run_id: str, owner: str, after: int = 0) -> tuple[dict, list[dict]]:
        with self._transaction() as (db, now):
            self._require_owner(db, run_id, owner)
            row, events = _status(db, run_id, after)
            if row["result"] is not None:
                _record(db, now, run_id, "mcp", "read")
            return row, events

    def status(self, run_id: str, after: int = 0) -> tuple[dict, list[dict]]:
        """Atomically return a local operator's snapshot and next page of events."""
        with self._transaction() as (db, _):
            return _status(db, run_id, after)

    def audit(self, run_id: str, action: str, actor: str = "viewer") -> None:
        if action not in ("read", "export", "deny") or actor not in ("cli", "viewer", "mcp"):
            raise RegistryError("Unknown audit operation.")
        with self._transaction() as (db, now):
            _get(db, run_id)
            _record(db, now, run_id, actor, action)

    def history(self, run_id: str) -> list[dict]:
        with self._transaction() as (db, _):
            _get(db, run_id)
            return [
                dict(row)
                for row in db.execute(
                    "SELECT * FROM audit WHERE run_id=? ORDER BY rowid", (run_id,)
                )
            ]

    def get(self, run_id: str) -> dict:
        with self._transaction() as (db, _):
            return _get(db, run_id)

    def list_runs(self) -> list[dict]:
        with self._transaction() as (db, _):
            rows = db.execute("SELECT * FROM runs ORDER BY sequence DESC").fetchall()
        return [_decode(row) for row in rows]

    def claim(self, run_id: str, *, lease: str | None = None) -> bool:
        with self._transaction() as (db, now):
            updated = db.execute(
                """UPDATE runs SET state = 'running', stage = 'running',
                                   started_at = ?, updated_at = ?
                   WHERE id = ? AND sequence = (
                       SELECT sequence FROM runs WHERE state = 'queued' ORDER BY sequence LIMIT 1
                   ) AND NOT EXISTS (SELECT 1 FROM runs WHERE state = 'running')""",
                (now, now, run_id),
            )
            if updated.rowcount == 1:
                if lease is not None:
                    db.execute("INSERT INTO runner_leases VALUES(?,?,?)", (lease, run_id, now))
                return True
            # Keep a live waiter in line while expiring registrations abandoned
            # before worker startup. Avoid writing on every polling interval.
            db.execute(
                """UPDATE runs SET updated_at = ?
                   WHERE id = ? AND state = 'queued' AND updated_at <= ?""",
                (now, run_id, now - 60),
            )
            return False

    def renew(self, token: str) -> bool:
        with self._transaction() as (db, now):
            updated = db.execute(
                """UPDATE runner_leases SET renewed=? WHERE token=? AND run_id
                   IN (SELECT id FROM runs WHERE state='running')""",
                (now, token),
            )
            return updated.rowcount == 1

    @contextmanager
    def heartbeat(self, token: str, interval: float = 3):
        """Renew outside the browser call. A failed renewal cannot revive an expired job."""
        stop = Event()

        def pulse():
            while not stop.wait(interval):
                try:
                    if not self.renew(token):
                        return
                except RegistryError:
                    # The next transaction independently fences expired work.
                    return

        thread = Thread(target=pulse, daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join()

    def abandoned(self) -> list[str]:
        with self._transaction() as (db, _):
            return [
                row[0]
                for row in db.execute(
                    """SELECT token FROM runner_leases LEFT JOIN runs ON run_id=id
                   WHERE run_id IS NULL OR state!='running'"""
                )
            ]

    def released(self, token: str) -> None:
        with self._transaction() as (db, _):
            db.execute(
                """DELETE FROM runner_leases WHERE token=? AND
                   (run_id IS NULL OR run_id NOT IN (SELECT id FROM runs WHERE state='running'))""",
                (token,),
            )

    def progress(self, run_id: str, stage: str, *, checkpoint: dict | None = None) -> None:
        with self._transaction() as (db, now):
            db.execute(
                """UPDATE runs SET stage=?, updated_at=?, result=COALESCE(?, result)
                   WHERE id=? AND state='running' AND cancel_requested=0""",
                (stage, now, _encode(checkpoint) if checkpoint else None, run_id),
            )

    def finish(
        self, run_id: str, result: dict, exit_code: int, *, lease: str | None = None
    ) -> dict:
        if type(exit_code) is not int or exit_code not in range(6):
            raise RegistryError("Invalid comparison exit code.")
        with self._transaction() as (db, now):
            row = _get(db, run_id)
            if row["exit_code"] is not None:
                return row
            active = db.execute(
                "SELECT token FROM runner_leases WHERE run_id=?", (run_id,)
            ).fetchone()
            if active and active["token"] != lease:
                raise RegistryError("Comparison belongs to a different worker.")
            # For interrupted or failed cleanup retain the private token. A
            # replacement can identify and remove only this job's resources.
            if active and exit_code not in (3, 4):
                db.execute("DELETE FROM runner_leases WHERE token=?", (lease,))
            if row["state"] == "queued" and exit_code < 3:
                raise RegistryError("A comparison must start before reporting a verdict.")
            if row["cancel_requested"] or exit_code == 5:
                state = "cancelled"
                # Only a cancellation report may survive a race with the worker.
                encoded = None
                if exit_code == 5 and result.get("verdict") in (None, "inconclusive", "regression"):
                    encoded = _encode(result)
                exit_code = 5
            else:
                state = "error" if exit_code in (3, 4) else "finished"
                # Preserve worker cleanup and error state separately from
                # the confirmed violation in a previously completed case.
                if (
                    state == "error"
                    and result.get("verdict") == "regression"
                    and result.get("first_difference")
                ):
                    exit_code = 1
                encoded = _encode(result)
            db.execute(
                """UPDATE runs SET state = ?, stage = ?, cancel_requested = ?, result = ?,
                                   exit_code = ?, updated_at = ?, finished_at = ? WHERE id = ?""",
                (state, state, state == "cancelled", encoded, exit_code, now, now, run_id),
            )
            return _get(db, run_id)

    def cancel(self, run_id: str, *, actor: str = "cli") -> dict:
        if actor not in ("cli", "viewer", "mcp", "worker"):
            raise RegistryError("Unknown cancellation source.")
        with self._transaction() as (db, now):
            row = _get(db, run_id)
            if row["exit_code"] is not None or row["cancel_requested"]:
                return row
            _record(db, now, run_id, actor, "cancel")
            if row["state"] == "queued":
                db.execute(
                    """UPDATE runs SET state = 'cancelled', stage = 'cancelled',
                       cancel_requested = 1, exit_code = 5, updated_at = ?, finished_at = ?
                       WHERE id = ?""",
                    (now, now, run_id),
                )
            else:
                db.execute(
                    "UPDATE runs SET cancel_requested=1, stage='cancelling' WHERE id=?",
                    (run_id,),
                )
            return _get(db, run_id)

    def cancelled(self, run_id: str) -> bool:
        row = self.get(run_id)
        return row["cancel_requested"] or row["stage"] == "interrupted"

    def purge(self, run_id: str) -> dict:
        """Erase evidence and retain the plan and request key for safe retries."""
        with self._transaction() as (db, now):
            row = _get(db, run_id)
            if row["exit_code"] is None:
                raise RegistryError("Wait for the run to finish before deleting its evidence.")
            if row["state"] == "purged":
                return row
            db.execute(
                """UPDATE runs SET state = 'purged', stage = 'purged', result = NULL,
                       exit_code = 2, updated_at = ? WHERE id = ?""",
                (now, run_id),
            )
            return _get(db, run_id)
