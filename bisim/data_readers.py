"""Trusted read broker for operator-selected, frozen synthetic data.

Only the coordinator sees locations, schema definitions and raw facts. A mapping
can name columns, never a connection string, predicate, expression or command.
"""

import json
import os
import re
import sqlite3
import time
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path

CAPABILITIES = {
    profile: {
        "inspection": mode is not None,
        "snapshot": mode,
        "comparison": profile in ("sqlite", "postgres", "mysql", "mongodb"),
        "cdc": False,
        "write": False,
    }
    for profile, mode in (
        ("sqlite", "offline"),
        ("postgres", "repeatable_read"),
        ("mysql", "innodb_consistent_snapshot"),
        ("mongodb", "snapshot_session"),
        ("sqlserver", None),
    )
}
MAX_METADATA = 2**20
MAX_OBJECTS = 4096
MAX_ROW = 2**20
MAX_RECORDS = 10_000_000
IDENTIFIER = re.compile("[A-Za-z_][A-Za-z0-9_]{0,62}")


class ReaderError(RuntimeError):
    """Public reason only. Never include server messages or private input."""


def _pairs(entries):
    result = dict(entries)
    if len(result) != len(entries):
        raise ReaderError("invalid_reader_config")
    return result


def _config(location):
    if not isinstance(location, str) or not re.fullmatch("BISIM_READER_[A-Z0-9_]{1,48}", location):
        raise ReaderError("invalid_reader_config")
    value = os.environ.get(location, "")
    if not 0 < len(value) <= 4096:
        raise ReaderError("missing_reader_config")
    settings = json.loads(value, object_pairs_hook=_pairs)
    if (
        type(settings) is not dict
        or settings.keys() != {"port", "database", "user", "password"}
        or type(settings["port"]) is not int
        or not 1024 <= settings["port"] <= 65535
        or not all(IDENTIFIER.fullmatch(settings[k]) for k in ("user", "database"))
        or not isinstance(settings["password"], str)
        or not settings["password"]
    ):
        raise ReaderError("invalid_reader_config")
    return {"host": "127.0.0.1", **settings}


class Snapshot:
    def __init__(self, profile, version, driver):
        self.profile = profile
        self._metadata = {"profile": profile, "version": version, "driver": driver, "objects": []}
        self._budget = MAX_METADATA
        self._tables = {}
        self._remaining = MAX_RECORDS
        self._deadline = time.monotonic() + 900

    def add(self, item):
        objects = self._metadata["objects"]
        self._budget -= len(json.dumps(item, allow_nan=False))
        if len(objects) >= MAX_OBJECTS or self._budget < 0:
            raise ReaderError("inventory_limit")
        objects.append(item)

    def inventory(self):
        return self._metadata

    def rows(self, table, columns):
        try:
            if not CAPABILITIES[self.profile]["comparison"]:
                raise ReaderError("inspection_only")
            if (
                not IDENTIFIER.fullmatch(table)
                or table not in self._tables
                or not 1 <= len(columns) <= 64
                or len(set(columns)) != len(columns)
                or any(not IDENTIFIER.fullmatch(name) for name in columns)
                or (self._tables[table] is not None and not set(columns) <= self._tables[table])
            ):
                raise ReaderError("projection_denied")
            for row in self._scan(table, tuple(columns)):
                self._remaining -= 1
                if self._remaining < 0 or time.monotonic() > self._deadline:
                    raise ReaderError("reader_limit")
                yield row
        except ReaderError:
            raise
        except Exception:  # noqa: BLE001 - mask database values and driver diagnostics
            raise ReaderError("incomplete_read") from None


class SQLiteSnapshot(Snapshot):
    def __init__(self, db):
        super().__init__("sqlite", sqlite3.sqlite_version, "sqlite3")
        self._db = db
        if sqlite3.sqlite_version_info < (3, 37):
            raise ReaderError("unsupported_sqlite")
        if hasattr(db, "setlimit"):
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_ROW)
            db.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, 512)
        db.set_progress_handler(lambda: int(time.monotonic() > self._deadline), 10000)
        db.executescript("PRAGMA trusted_schema=OFF; PRAGMA query_only=ON; BEGIN;")
        for kind, name, sql in db.execute(
            "SELECT type, name, sql FROM main.sqlite_schema ORDER BY type, name LIMIT 4097"
        ):
            self.add({"kind": kind, "name": name, "definition": sql})
        for _, name, kind, *_ in db.execute("PRAGMA main.table_list"):
            if kind != "table" or name.startswith("sqlite_") or not IDENTIFIER.fullmatch(name):
                continue
            # Identifiers are validated above. Views, virtual and shadow tables,
            # generated columns and SQLite's implicit rowid are never projected.
            fields = db.execute(f'PRAGMA main.table_xinfo("{name}")').fetchall()
            self._tables[name] = {field[1] for field in fields if field[6] == 0}
            if name.casefold() == "runs" and {"request_hash", "plan", "state"} <= {
                column.casefold() for column in self._tables[name]
            }:
                raise ReaderError("registry_denied")

    def _scan(self, table, columns):
        projection = ", ".join(f't."{name}"' for name in columns)
        if not hasattr(self._db, "setlimit"):
            # Python 3.10 lacks Connection.setlimit. Check lengths inside the
            # very same snapshot before decoding any large Python objects.
            size = " + ".join(f'coalesce(length(CAST(t."{c}" AS BLOB)), 0)' for c in columns)
            if self._db.execute(
                f'SELECT 1 FROM main."{table}" AS t NOT INDEXED WHERE ({size}) > ? LIMIT 1',
                (MAX_ROW,),
            ).fetchone():
                raise ReaderError("reader_limit")
        with closing(
            self._db.execute(f'SELECT {projection} FROM main."{table}" AS t NOT INDEXED')
        ) as cursor:
            for values in cursor:
                yield dict(zip(columns, values, strict=True))


@contextmanager
def _sqlite(location):
    path = Path(location).absolute()
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_STATE_HOME")
    default = Path(base) if base else Path.home() / ".local" / "state"
    private = Path(os.environ.get("BISIM_STATE_HOME", default / "bisim")).resolve()
    if (
        str(path).startswith(("//", "\\\\"))
        or path.suffix.lower() not in (".db", ".sqlite", ".sqlite3")
        or path.name.casefold() == "runs.sqlite3"
        or path.is_relative_to(private)
        or path.resolve(strict=True) != path
        or not path.is_file()
        or path.stat().st_nlink != 1
        or not 100 <= path.stat().st_size <= 8 * 2**30
        or any(Path(str(path) + suffix).exists() for suffix in ("-wal", "-shm", "-journal"))
    ):
        raise ReaderError("snapshot_denied")
    info = path.stat()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
        snapshot = SQLiteSnapshot(db)
        if not os.path.samestat(info, path.stat()):
            raise ReaderError("snapshot_replaced")
        snapshot.identity = f"sqlite:{info.st_dev}:{info.st_ino}" if info.st_ino else str(path)
        yield snapshot


@contextmanager
def open_reader(profile: str, location: str):
    """Open exactly one independent read transaction, always close on failure."""
    resources = ExitStack()
    try:
        if profile == "sqlite":
            context = _sqlite(location)
        elif profile in ("postgres", "mysql", "mongodb"):
            from .data_server_reader import server

            config = _config(location)
            identity = f"{profile}:{config['port']}:{config['database']}"
            context = server(profile, config)
        else:
            raise ReaderError("unsupported_reader")
        snapshot = resources.enter_context(context)
        if profile != "sqlite":
            snapshot.identity = identity
    except ReaderError:
        raise
    except ImportError:
        raise ReaderError("missing_driver") from None
    except Exception:  # noqa: BLE001 - no private endpoint information at this boundary
        raise ReaderError("snapshot_unavailable") from None
    try:
        yield snapshot
    finally:
        try:
            resources.close()
        except Exception:  # noqa: BLE001 - redact optional driver errors
            raise ReaderError("snapshot_close_failed") from None
