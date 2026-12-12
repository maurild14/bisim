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


class Registry:
    """Use a private directory created and authorized by the coordinator.

    Each worker renews its lease through progress at least every 15 minutes.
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
        except (sqlite3.Error, OSError):
            raise RegistryError("Cannot open the private registry.") from None

    @contextmanager
    def _transaction(self):
        # Take the write lock before inspecting the queue or a cancellation.
        # No connection or lock survives the individual registry operation.
        try:
            with closing(sqlite3.connect(self.path)) as db, db:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA foreign_keys = ON")
                db.execute("BEGIN IMMEDIATE")
                now = time.time()
                db.execute(
                    """UPDATE runs SET
                        state = CASE WHEN cancel_requested THEN 'cancelled' ELSE 'error' END,
                        stage = 'interrupted',
                        exit_code = CASE WHEN cancel_requested THEN 5 ELSE 4 END,
                        updated_at = ?, finished_at = ?
                       WHERE state IN ('queued', 'running') AND updated_at <= ?""",
                    (now, now, now - 15 * 60),
                )
                yield db, now
        except (sqlite3.Error, UnicodeError):
            raise RegistryError("Cannot access the private registry.") from None

    def register(
        self, plan: dict, request_id: str | None = None, parent_id: str | None = None
    ) -> tuple[dict, bool]:
        encoded = _encode(plan)
        with self._transaction() as (db, now):
            key = None
            if request_id is not None:
                if not isinstance(request_id, str) or not request_id.strip():
                    raise RegistryError("Expected a nonempty request key.")
                key = hashlib.sha256(request_id.encode()).digest()
                row = db.execute("SELECT * FROM runs WHERE request_hash = ?", (key,)).fetchone()
                if row is not None:
                    if row["plan"] != encoded or row["parent_id"] != parent_id:
                        raise RegistryError("Request key already used for a different comparison.")
                    return _decode(row), False
            if parent_id is not None:
                _get(db, parent_id)
            run_id = secrets.token_hex(16)
            db.execute(
                """INSERT INTO runs
                   (id, request_hash, parent_id, plan, state, stage, created_at, updated_at)
                   VALUES (?, ?, ?, ?, 'queued', 'queued', ?, ?)""",
                (run_id, key, parent_id, encoded, now, now),
            )
            return _get(db, run_id), True

    def get(self, run_id: str) -> dict:
        with self._transaction() as (db, _):
            return _get(db, run_id)

    def list_runs(self) -> list[dict]:
        with self._transaction() as (db, _):
            rows = db.execute("SELECT * FROM runs ORDER BY sequence DESC").fetchall()
        return [_decode(row) for row in rows]

    def claim(self, run_id: str) -> bool:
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
                return True
            # Keep a live waiter in line while expiring registrations abandoned
            # before worker startup. Avoid writing on every polling interval.
            db.execute(
                """UPDATE runs SET updated_at = ?
                   WHERE id = ? AND state = 'queued' AND updated_at <= ?""",
                (now, run_id, now - 60),
            )
            return False

    def progress(self, run_id: str, stage: str) -> None:
        with self._transaction() as (db, now):
            db.execute(
                "UPDATE runs SET stage = ?, updated_at = ? WHERE id = ? AND state = 'running'",
                (stage, now, run_id),
            )

    def finish(self, run_id: str, result: dict, exit_code: int) -> dict:
        if type(exit_code) is not int or exit_code not in range(6):
            raise RegistryError("Invalid comparison exit code.")
        with self._transaction() as (db, now):
            row = _get(db, run_id)
            if row["exit_code"] is not None:
                return row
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
                encoded = _encode(result)
            db.execute(
                """UPDATE runs SET state = ?, stage = ?, cancel_requested = ?, result = ?,
                                   exit_code = ?, updated_at = ?, finished_at = ? WHERE id = ?""",
                (state, state, state == "cancelled", encoded, exit_code, now, now, run_id),
            )
            return _get(db, run_id)

    def cancel(self, run_id: str) -> dict:
        with self._transaction() as (db, now):
            row = _get(db, run_id)
            if row["exit_code"] is not None or row["cancel_requested"]:
                return row
            if row["state"] == "queued":
                db.execute(
                    """UPDATE runs SET state = 'cancelled', stage = 'cancelled',
                       cancel_requested = 1, exit_code = 5, updated_at = ?, finished_at = ?
                       WHERE id = ?""",
                    (now, now, run_id),
                )
            else:
                db.execute("UPDATE runs SET cancel_requested = 1 WHERE id = ?", (run_id,))
            return _get(db, run_id)

    def cancelled(self, run_id: str) -> bool:
        return self.get(run_id)["cancel_requested"]

    def purge(self, run_id: str) -> dict:
        """Erase evidence and retain the plan and request key for safe retries."""
        with self._transaction() as (db, now):
            row = _get(db, run_id)
            if row["exit_code"] is None:
                raise RegistryError("Wait for the run to finish before deleting its evidence.")
            if row["state"] == "purged":
                return row
            db.execute("PRAGMA secure_delete = ON")
            db.execute(
                """UPDATE runs SET state = 'purged', stage = 'purged', result = NULL,
                       exit_code = 2, updated_at = ? WHERE id = ?""",
                (now, run_id),
            )
            return _get(db, run_id)
