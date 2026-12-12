"""Project-private transactional storage for the local shared coordinator."""

import base64
import hashlib
import json
import os
import secrets
import sqlite3
import stat
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import __version__
from .registry import EVIDENCE_TTL, METADATA_TTL
from .source import ConfigurationError

DAY = 86400
LEASE = 60
LINK = 60
WAIT = 900

_SCHEMA = """
CREATE TABLE IF NOT EXISTS active_engine (id INTEGER PRIMARY KEY CHECK(id=1), version TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY, owner BLOB NOT NULL, request BLOB NOT NULL, fingerprint BLOB NOT NULL,
    created REAL NOT NULL, state TEXT NOT NULL, finished REAL, plan BLOB, report BLOB,
    runner BLOB, lease BLOB, expires REAL, link BLOB, deadline REAL, engine TEXT NOT NULL,
    UNIQUE(owner, request)
);
CREATE UNIQUE INDEX IF NOT EXISTS busy ON jobs(runner) WHERE state='running';
CREATE TABLE IF NOT EXISTS spend (day INTEGER PRIMARY KEY, cents INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS audit (
    job TEXT REFERENCES jobs(id) ON DELETE CASCADE, at REAL, actor BLOB, action TEXT, engine TEXT
);
"""


def valid_identity(value):
    return type(value) is str and bool(value) and value.strip() == value


@dataclass(frozen=True)
class Policy:
    members: frozenset[str]
    runners: frozenset[bytes]  # SHA-256 digests of distinct operator-provisioned random keys.
    concurrency: int = 1
    pending: int = 4
    price_cents: int = 1
    daily_cents: int = 10
    evidence_ttl: int = EVIDENCE_TTL
    metadata_ttl: int = METADATA_TTL

    def __post_init__(self):
        for field in ("members", "runners"):
            values = getattr(self, field)
            if type(values) not in (set, frozenset):
                raise ConfigurationError("Expected a set of project identities.")
            object.__setattr__(self, field, frozenset(values))
        limits = (
            self.concurrency,
            self.pending,
            self.price_cents,
            self.daily_cents,
            self.evidence_ttl,
            self.metadata_ttl,
        )
        if (
            any(type(x) is not int or not 0 < x <= 2**31 for x in limits)
            or self.evidence_ttl > min(EVIDENCE_TTL, self.metadata_ttl)
            or self.metadata_ttl > METADATA_TTL
            or any(not valid_identity(x) for x in self.members)
            or any(type(x) is not bytes or len(x) != 32 for x in self.runners)
        ):
            raise ConfigurationError("Invalid project limits or runner identities.")


def digest(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


def encode(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def audit(db, job, now, actor, action):
    db.execute("INSERT INTO audit VALUES (?,?,?,?,?)", (job, now, actor, action, __version__))


class Queue:
    def __init__(
        self, directory: Path, scope: tuple[str, str], policy: Policy, key: bytes, engine: str
    ):
        self.policy = policy
        self.engine = engine
        self.scope = digest(encode(scope))
        self.owners = {digest(self.scope + encode(member)) for member in policy.members}
        self.cipher = AESGCM(key)
        # Keep SQLite journal names within the Windows path limit.
        name = base64.b32encode(self.scope[:16]).decode().rstrip("=")
        self.path = directory / ("s-" + name + ".db")
        try:
            self.path.touch(mode=0o600, exist_ok=False)
        except FileExistsError:
            pass
        info = self.path.lstat()
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or os.name == "posix"
            and (info.st_uid != os.getuid() or info.st_mode & 0o077)
        ):
            raise ConfigurationError("Expected a private project queue.")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
                # Only a new database may establish a binding. Never reset one on error.
                db.execute(
                    "CREATE TABLE binding (id INTEGER PRIMARY KEY CHECK(id=1), tag BLOB NOT NULL)"
                )
                nonce = secrets.token_bytes(12)
                tag = nonce + self.cipher.encrypt(nonce, b"", b"shared-queue-v1" + self.scope)
                db.execute("INSERT INTO binding VALUES (1, ?)", (tag,))
            self._authenticate(db)
            db.executescript("BEGIN IMMEDIATE;\n" + _SCHEMA)
            if "engine" not in {col[1] for col in db.execute("PRAGMA table_info(jobs)")}:
                db.execute("ALTER TABLE jobs ADD COLUMN engine TEXT NOT NULL DEFAULT ''")
            db.execute("INSERT OR REPLACE INTO active_engine VALUES (1,?)", (engine,))
            db.execute(
                """UPDATE jobs SET state='interrupted', finished=?, plan=NULL, lease=NULL
                   WHERE state IN ('queued','running') AND engine!=?""",
                (time.time(), engine),
            )

    def _authenticate(self, db):
        try:
            row = db.execute("SELECT tag FROM binding WHERE id=1").fetchone()
            tag = row[0] if row else None
            if type(tag) is not bytes or len(tag) != 28:
                raise InvalidTag
            self.cipher.decrypt(tag[:12], tag[12:], b"shared-queue-v1" + self.scope)
        except (InvalidTag, sqlite3.Error):
            raise ConfigurationError(
                "Cannot authenticate the project queue. Check the organization key."
            ) from None

    def seal(self, job, owner, kind, data):
        nonce = secrets.token_bytes(12)
        aad = self.scope + owner + encode((job, kind))
        return nonce + self.cipher.encrypt(nonce, encode(data), aad)

    def open(self, row, kind):
        data = row[kind]
        aad = self.scope + row["owner"] + encode((row["id"], kind))
        try:
            return json.loads(self.cipher.decrypt(data[:12], data[12:], aad))
        except (InvalidTag, ValueError, TypeError):
            raise ConfigurationError("Cannot authenticate the shared object.") from None

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            db.create_function("is_member", 1, self.owners.__contains__)
            db.create_function("is_runner", 1, self.policy.runners.__contains__)
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA secure_delete=ON")
            db.execute("BEGIN IMMEDIATE")
            self._authenticate(db)
            self._check_engine(db)
            now = time.time()
            self._retire(db, now)
            # A denied read must not undo an expiry or return expired evidence.
            if db.total_changes:
                db.commit()
                db.execute("BEGIN IMMEDIATE")
                self._check_engine(db)
                now = time.time()
                self._retire(db, now)
            yield db, now

    def _check_engine(self, db):
        if not db.execute("SELECT 1 FROM active_engine WHERE version=?", (self.engine,)).fetchone():
            raise PermissionError("The coordinator engine changed. Restart this worker.")

    def _retire(self, db, now):
        db.execute(
            """UPDATE jobs SET state='interrupted', finished=expires, plan=NULL, lease=NULL
                      WHERE state='running' AND expires<=?""",
            (now,),
        )
        db.execute(
            """UPDATE jobs SET state='expired', finished=created+?, plan=NULL
                      WHERE state='queued' AND created<=?""",
            (WAIT, now - WAIT),
        )
        db.execute(
            """UPDATE jobs SET state='interrupted', finished=?, plan=NULL, lease=NULL
               WHERE state IN ('queued','running') AND
               (NOT is_member(owner) OR (state='running' AND NOT is_runner(runner)))""",
            (now,),
        )
        db.execute("UPDATE jobs SET link=NULL, deadline=NULL WHERE deadline<=?", (now,))
        db.execute(
            """UPDATE jobs SET state='purged', report=NULL, link=NULL, deadline=NULL
                      WHERE report IS NOT NULL AND finished<=?""",
            (now - self.policy.evidence_ttl,),
        )
        db.execute("DELETE FROM jobs WHERE finished<=?", (now - self.policy.metadata_ttl,))
        db.execute("DELETE FROM audit WHERE at<=?", (now - self.policy.metadata_ttl,))
        db.execute("DELETE FROM spend WHERE day<?", (int(now // DAY),))

    def admit(self, db, now):
        count = db.execute("SELECT count(*) FROM jobs WHERE state='queued'").fetchone()[0]
        if count >= self.policy.pending:
            raise OverflowError("Project queue is full.")
        day = int(now // DAY)
        db.execute("INSERT OR IGNORE INTO spend VALUES (?,0)", (day,))
        charged = db.execute(
            """UPDATE spend SET cents=cents+? WHERE day=? AND cents+?<=?""",
            (self.policy.price_cents, day, self.policy.price_cents, self.policy.daily_cents),
        )
        if not charged.rowcount:
            raise OverflowError("Daily project budget exhausted.")
