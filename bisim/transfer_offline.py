"""Freeze and backfill one synthetic library into a new, disposable generation."""

import re
import secrets
import sqlite3
import time
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from .rehearsal import fingerprint

_BRANCHES = [("north",), ("south",)]
_LOANS = [
    ("north", 17, "S-08", 0),
    ("north", 41, "S-09", 0),
    ("south", 17, "S-32", 0),
    ("south", 41, "S-33", 0),
]
_READ = {
    "branches": "SELECT branch FROM branches ORDER BY branch",
    "loans": "SELECT branch, local, borrower, released FROM loans ORDER BY branch, local",
    "history": "SELECT branch, local, event FROM history ORDER BY id",
}
_INSERT = {
    "branches": "INSERT INTO branches(branch) VALUES (?)",
    "loans": "INSERT INTO loans(branch,local,borrower,released) VALUES (?,?,?,?)",
    "history": "INSERT INTO history(branch,local,event) VALUES (?,?,?)",
}
_CHECKPOINTS = (
    "CREATE TABLE generation (seal TEXT NOT NULL PRIMARY KEY)",
    "CREATE TABLE progress (ordinal INTEGER PRIMARY KEY, seal TEXT NOT NULL)",
)


def ddl(target):
    if target not in ("sqlite", "postgres", "source"):
        raise ValueError("invalid_target")
    identity = (
        "id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY"
        if target == "postgres"
        else "id INTEGER PRIMARY KEY AUTOINCREMENT"
    )
    prefix = "" if target == "source" else identity + ", "
    key = "PRIMARY KEY" if target == "source" else "UNIQUE"
    return [
        "CREATE TABLE branches (branch TEXT PRIMARY KEY NOT NULL)",
        (
            f"CREATE TABLE loans ({prefix}branch TEXT NOT NULL REFERENCES branches(branch), "
            "local INTEGER NOT NULL, borrower TEXT NOT NULL, released INTEGER NOT NULL "
            f"CHECK (released BETWEEN 0 AND 3), {key} (branch, local))"
        ),
        (
            f"CREATE TABLE history ({identity}, branch TEXT NOT NULL, local INTEGER NOT NULL, "
            "event TEXT NOT NULL, FOREIGN KEY (branch, local) REFERENCES loans(branch, local))"
        ),
        "CREATE INDEX loans_borrower ON loans(borrower)",
    ]


class _SQLite:
    def __init__(self, root):
        self.path = root / (secrets.token_hex(12) + ".db")
        self.writer = None
        self.reconnect()
        self.reader = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)
        self.reader.execute("PRAGMA query_only = ON")

    def reconnect(self):
        if self.writer:
            self.writer.close()
        self.writer = sqlite3.connect(self.path)
        self.writer.execute("PRAGMA foreign_keys = ON")

    def execute(self, sql, params=()):
        return self.writer.execute(sql, params)

    def observe(self, sql, params=()):
        return self.reader.execute(sql, params).fetchall()

    def commit(self):
        self.writer.commit()

    def rollback(self):
        self.writer.rollback()

    def fence(self):
        if self.writer.in_transaction:
            raise ValueError("uncommitted_write")
        self.writer.execute("PRAGMA query_only = ON")

    def reopen(self):
        self.writer.execute("PRAGMA query_only = OFF")

    def close(self):
        self.writer.close()
        self.reader.close()


def _rows(db):
    return {name: db.observe(sql) for name, sql in _READ.items()}


def _digest(rows):
    return fingerprint({name: [list(r) for r in values] for name, values in rows.items()})


def _check(condition):
    if not condition:
        raise ValueError("unverified_generation")


def _populate(db, target, records):
    for statement in ddl(target):
        db.execute(statement)
    for stage, rows in records.items():
        for row in rows:
            db.execute(_INSERT[stage], row)
    db.commit()
    _check(_rows(db) == records)


def _seed(db, target):
    _populate(db, target, {"branches": _BRANCHES, "loans": _LOANS, "history": []})


def _parts(records, mapping):
    for name, rows in records.items():
        # Include a receipt even for a planned, empty range.
        for start in range(0, max(len(rows), 1), 2):
            part = rows[start : start + 2]
            if name == "loans" and mapping == "swap":
                part = [("south" if b == "north" else "north", *rest) for b, *rest in part]
            yield name, part


def _receipts(parts, pin):
    return [
        dict(pin, stage=name, index=index, rows=len(rows), digest=_digest({name: rows}))
        for index, (name, rows) in enumerate(parts)
    ]


def _reconcile(db, pin, parts, receipts):
    """A missing acknowledgement permits replay only after checking the committed prefix."""
    _check(db.observe("SELECT seal FROM generation") == [(fingerprint(pin),)])
    ledger = db.observe("SELECT ordinal, seal FROM progress ORDER BY ordinal")
    done = len(ledger)
    _check(ledger == [(r["index"], fingerprint(r)) for r in receipts[:done]])
    expected = {key: [] for key in _READ}
    for stage, rows in parts[:done]:
        expected[stage].extend(rows)
    expected["loans"].sort()
    _check(_rows(db) == expected)
    return done


def _backfill(db, target, records, pin, interruption):
    # Constraints are enforced from the first insert. Build the lookup index after load.
    *tables, index = ddl(target)
    for statement in tables:
        db.execute(statement)
    for statement in _CHECKPOINTS:
        db.execute(statement)
    db.execute("INSERT INTO generation VALUES (?)", (fingerprint(pin),))
    db.commit()
    parts = list(_parts(records, pin["mapping"]))
    receipts = _receipts(parts, pin)
    resume = None
    position = 0
    while position < len(parts):
        stage, rows = parts[position]
        for row in rows:
            db.execute(_INSERT[stage], row)
        db.execute("INSERT INTO progress VALUES (?,?)", (position, fingerprint(receipts[position])))
        if position == 1 and interruption != "none" and resume is None:
            if interruption == "after":
                db.commit()
            # Disconnect instead of consulting a possibly stale writer or retrying blindly.
            db.reconnect()
            resume = _reconcile(db, pin, parts, receipts)
            _check(resume == (1 if interruption == "before" else 2))
            position = resume
            continue
        db.commit()
        position += 1
    db.execute(index)
    db.commit()
    _check(_reconcile(db, pin, parts, receipts) == len(parts))
    return receipts, resume


def _probe(db):
    before = _rows(db)
    previous = db.observe("SELECT MAX(id) FROM loans")[0][0]
    db.execute(_INSERT["loans"], ("south", 91, "S-44", 0))
    db.execute(_INSERT["history"], ("south", 91, "created"))
    db.commit()
    _check(db.observe("SELECT id FROM loans WHERE local = 91")[0][0] > previous)
    _check(db.observe("SELECT id FROM history WHERE local = 91")[0][0] > len(before["history"]))
    _check(len(before["loans"]) + 1 == len(_rows(db)["loans"]))


@dataclass
class _Run:
    root: Path
    server: object
    source: _SQLite
    snapshot: _SQLite
    migrated: object
    evidence: dict

    @contextmanager
    def clone(self, side):
        if side not in ("R", "T", "M"):
            raise ValueError("invalid_side")
        postgres = self.server if side != "R" else None
        template = self.migrated if side == "M" and postgres else None
        if template:
            contract = [*ddl("postgres"), *_CHECKPOINTS]
            identities = ("loans", "history")
            sequences = template.verify(contract, identities)
        with closing(postgres.database(template) if postgres else _SQLite(self.root)) as db:
            if side == "T":
                _seed(db, "postgres" if postgres else "sqlite")
            else:
                base = self.snapshot if side == "R" else self.migrated
                if postgres:
                    _check(db.verify(contract, identities) == sequences)
                else:
                    base.reader.backup(db.writer)
                _check(_rows(db) == _rows(base))
            yield db


def _elapsed(start):
    return (time.monotonic_ns() - start + 999999) // 1000000


@contextmanager
def rehearse(target, mapping, proposal, interruption="none"):
    if (
        target not in ("sqlite", "postgres")
        or mapping not in ("preserve", "swap")
        or type(proposal) is not str
        or not re.fullmatch("[0-9a-f]{64}", proposal)
        or interruption not in ("none", "before", "after")
    ):
        raise ValueError("invalid_offline_request")
    try:
        with ExitStack() as stack:
            root = Path(stack.enter_context(TemporaryDirectory())).resolve()
            server = None
            if target == "postgres":
                from .transfer_postgres import server as start

                server = stack.enter_context(start())
            source = stack.enter_context(closing(_SQLite(root)))
            _seed(source, "source")
            pause = time.monotonic_ns()
            source.fence()
            records = _rows(source)
            boundary = _digest(records)
            start_restore = time.monotonic_ns()
            snapshot = stack.enter_context(closing(_SQLite(root)))
            source.reader.backup(snapshot.writer)
            snapshot.reconnect()
            snapshot.fence()
            _check(snapshot.observe("PRAGMA integrity_check") == [("ok",)])
            _check(snapshot.observe("PRAGMA foreign_key_check") == [])
            restored = _rows(snapshot)
            _check(restored == records)
            restore_ms = _elapsed(start_restore)
            migrated = stack.enter_context(closing(server.database() if server else _SQLite(root)))
            pin = {
                "boundary": boundary,
                "generation": secrets.token_hex(16),
                "mapping": mapping,
                "proposal": proposal,
                "target": target,
            }
            chunks, resume = _backfill(migrated, target, restored, pin, interruption)
            migrated.fence()
            run = _Run(root, server, source, snapshot, migrated, {})
            with run.clone("M") as probe:
                _probe(probe)
            _check(_rows(source) == records)
            run.evidence.update(
                **pin,
                chunks=chunks,
                resumed=resume is not None,
                resume_index=resume,
                interruption=interruption,
                pause_ms=_elapsed(pause),
                restore_ms=restore_ms,
                generated_keys=True,
            )
            yield run
    except (sqlite3.Error, OSError):
        raise ValueError("offline_unavailable") from None
