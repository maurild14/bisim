"""Account-private repository workspaces, fenced updates and independent expiry."""

import hashlib
import json
import re
import secrets
import shutil
from contextlib import contextmanager
from pathlib import Path

from .inventory import _json
from .project import state_directory
from .registry import EVIDENCE_TTL, METADATA_TTL, Registry
from .rehearsal import canonical


class Denied(ValueError):
    """Only fixed codes from the broker cross the disclosure boundary."""


def require(ok, reason="invalid_input"):
    if not ok:
        raise Denied(reason)


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def load(data):
    require(len(data) <= 2**20, "input_limit")
    value = _json(data)
    canonical(value)
    return value


def uid():
    return secrets.token_hex(16)


def valid(key):
    require(isinstance(key, str) and re.fullmatch("[0-9a-f]{32}", key), "invalid_id")
    return key


class Store:
    def __init__(self, roots=(), *, namespace="repositories-v1"):
        self.root = state_directory(namespace, list(roots))
        self.registry = Registry(self.root)
        self.sweep()

    def sweep(self):
        with self.registry._transaction() as (db, now):
            db.execute("""CREATE TABLE IF NOT EXISTS repo_records(
              id TEXT PRIMARY KEY, workspace TEXT NOT NULL, created REAL NOT NULL,
              version INTEGER NOT NULL, body TEXT NOT NULL, checksum TEXT NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS repo_audit(
              at REAL, workspace TEXT, actor TEXT, action TEXT, destination TEXT,
              outcome TEXT, checksum TEXT)""")
            db.execute("DELETE FROM repo_audit WHERE at <= ?", (now - METADATA_TTL,))
            # Child records cannot prolong the life of a workspace.
            expired = db.execute(
                "SELECT id FROM repo_records WHERE id=workspace AND created<=?",
                (now - EVIDENCE_TTL,),
            ).fetchall()
            for row in expired:
                path = self.folder(row[0])
                if path.exists():
                    shutil.rmtree(path)
                db.execute("DELETE FROM repo_records WHERE workspace=?", (row[0],))
            db.execute("DELETE FROM repo_records WHERE created<=?", (now - EVIDENCE_TTL,))

    def folder(self, key):
        path = self.root / valid(key)
        require(path.resolve() == path, "invalid_directory")
        return path

    @contextmanager
    def transaction(self):
        with self.registry._transaction() as (db, now):
            yield Records(db, now)

    def read(self, key):
        with self.transaction() as tx:
            return tx.get(key)

    def recent(self):
        with self.transaction() as tx:
            return [
                r[0]
                for r in tx.db.execute(
                    "SELECT id FROM repo_records WHERE workspace=id ORDER BY created DESC LIMIT 24"
                )
            ]


class Records:
    def __init__(self, db, now):
        self.db, self.now = db, now

    def get(self, key):
        row = self.db.execute(
            "SELECT * FROM repo_records WHERE id=? AND created>?",
            (valid(key), self.now - EVIDENCE_TTL),
        ).fetchone()
        require(row is not None, "record_unavailable")
        require(
            hashlib.sha256(row["body"].encode()).hexdigest() == row["checksum"], "modified_record"
        )
        result = json.loads(row["body"])
        require(result["version"] == row["version"] and result["id"] == key, "modified_record")
        return result

    def save(self, record, action, actor="reviewer", destination="local"):
        if record["schema"] == "attempt/v1":
            from .repo_records import Attempt

            Attempt.model_validate({k: v for k, v in record.items() if k != "version"})
        prior = record.get("version", 0)
        record["version"] = prior + 1
        body = json.dumps(record, allow_nan=False, separators=(",", ":"))
        checksum = hashlib.sha256(body.encode()).hexdigest()
        key = valid(record["id"])
        workspace = valid(record.get("workspace", key))
        if prior:
            result = self.db.execute(
                "UPDATE repo_records SET version=?,body=?,checksum=? WHERE id=? AND version=? AND created>?",
                (prior + 1, body, checksum, key, prior, self.now - EVIDENCE_TTL),
            )
            require(result.rowcount == 1, "stale_update")
        else:
            self.db.execute(
                "INSERT INTO repo_records VALUES(?,?,?,?,?,?)",
                (key, workspace, self.now, 1, body, checksum),
            )
        self.db.execute(
            "INSERT INTO repo_audit VALUES(?,?,?,?,?,?,?)",
            (self.now, workspace, actor, action, destination, record["state"], checksum),
        )


def new_output(path):
    out = Path(path).absolute()
    require(
        out.parent.resolve(strict=True) == out.parent and not out.exists() and not out.is_symlink(),
        "output_conflict",
    )
    return out
