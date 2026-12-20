"""Move reviewed tables into PostgreSQL 17 and keep them current until a fenced handover.

A logical slot and its exported snapshot share one position. Batches, changes and the source
offset commit together in the target. Decoded values only ever travel as bound parameters.
"""

import functools
import hashlib
import json
import re
import sqlite3
import struct
from collections import namedtuple
from contextlib import closing
from decimal import Decimal, InvalidOperation
from pathlib import Path

import psycopg
from psycopg import errors, sql

from .repo_store import Denied, digest, require

VERSIONS = (17,)
_SESSION = (
    "-c datestyle=ISO -c intervalstyle=postgres -c extra_float_digits=3 -c bytea_output=hex"
    " -c timezone=UTC -c row_security=off -c lock_timeout=30s -c search_path=pg_catalog"
    " -c synchronous_commit=on"
)
# These need a new generation. Every other refusal can be retried after its cause is fixed.
_RESEED = {
    "history_gap",
    "schema_drift",
    "apply_conflict",
    "unsupported_truncate",
    "unsupported_replica_identity",
    "invalid_stream",
}
_NAME = "[A-Za-z_][A-Za-z0-9_]{0,62}"

# One row per database decides whether reviewed tables accept writes. FOR SHARE makes the
# fence wait for admitted writers and makes writers with an older snapshot fail.
_STATE = """
CREATE SCHEMA IF NOT EXISTS bisim_stream;
REVOKE ALL ON SCHEMA bisim_stream FROM PUBLIC;
CREATE TABLE IF NOT EXISTS bisim_stream.authority(
  one boolean PRIMARY KEY DEFAULT true CHECK (one), epoch bigint NOT NULL,
  writable boolean NOT NULL);
CREATE TABLE IF NOT EXISTS bisim_stream.generation(
  name text, number int, status text NOT NULL, reason text, seeded boolean NOT NULL,
  plan text NOT NULL, fingerprint text, source text, slot text, position bigint,
  fuzzy bigint NOT NULL DEFAULT 0, fence bigint, reconciled bigint, report jsonb,
  PRIMARY KEY (name, number));
CREATE TABLE IF NOT EXISTS bisim_stream.progress(
  name text, number int, relation text, last_key jsonb, copied bigint NOT NULL,
  done boolean NOT NULL, PRIMARY KEY (name, number, relation));
CREATE OR REPLACE FUNCTION bisim_stream.guard() RETURNS trigger
  LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
  PERFORM 1 FROM bisim_stream.authority WHERE writable FOR SHARE;
  IF NOT FOUND THEN RAISE EXCEPTION 'bisim_fenced' USING ERRCODE = '25006'; END IF;
  RETURN NULL;
END $$;
"""


def require_version(number):
    require(number // 10000 in VERSIONS, "unsupported_version")


# --- reviewed plan ---


def validate_plan(plan):
    """Every source and target column must be named once. Catalog checks happen later."""

    def relation(value):
        require(
            isinstance(value, str) and re.fullmatch(rf"{_NAME}\.{_NAME}", value), "invalid_plan"
        )
        return value

    require(isinstance(plan, dict) and set(plan) == {"tables", "excluded"}, "invalid_plan")
    tables, excluded = plan["tables"], plan["excluded"]
    require(isinstance(tables, list) and 0 < len(tables) <= 200, "invalid_plan")
    require(isinstance(excluded, list), "invalid_plan")
    for table in tables:
        require(
            isinstance(table, dict) and set(table) == {"source", "target", "columns"},
            "invalid_plan",
        )
        relation(table["source"])
        relation(table["target"])
        columns = table["columns"]
        require(isinstance(columns, dict) and columns, "invalid_plan")
        for name in [*columns, *columns.values()]:
            require(isinstance(name, str) and re.fullmatch(_NAME, name), "invalid_plan")
        require(len(set(columns.values())) == len(columns), "invalid_plan")
    sources = [table["source"] for table in tables] + [relation(name) for name in excluded]
    targets = [table["target"] for table in tables]
    require(len(set(sources)) == len(sources) and len(set(targets)) == len(targets), "invalid_plan")
    return plan


def invert_plan(plan, *, excluded=()):
    validate_plan(plan)
    tables = [
        {
            "source": table["target"],
            "target": table["source"],
            "columns": {new: old for old, new in table["columns"].items()},
        }
        for table in plan["tables"]
    ]
    return validate_plan({"tables": tables, "excluded": list(excluded)})


# --- pgoutput protocol version 1 ---

Transaction = namedtuple("Transaction", "start end changes")


class _Message:
    def __init__(self, data):
        self.data, self.at = bytes(data), 0

    def take(self, size):
        require(0 <= size <= len(self.data) - self.at, "invalid_stream")
        self.at += size
        return self.data[self.at - size : self.at]

    def number(self, kind):
        return struct.unpack("!" + kind, self.take(struct.calcsize("!" + kind)))[0]

    def text(self, size=None):
        if size is None:
            value = self.take(self.data.find(b"\0", self.at) - self.at)
            self.take(1)
        else:
            value = self.take(size)
        try:
            return value.decode()
        except UnicodeDecodeError:
            raise Denied("invalid_stream") from None

    def row(self, columns):
        require(self.number("h") == len(columns), "invalid_stream")
        row = {}
        for name, _ in columns:
            kind = self.take(1)
            if kind == b"t":
                row[name] = self.text(self.number("i"))
            elif kind in (b"n", b"u"):
                row[name] = None if kind == b"n" else ...
            else:
                raise Denied("invalid_stream")
        return row


def decode(messages, relations):
    """Return committed transactions with (relation, old row, new row) changes.

    ``relations`` holds the reviewed (column, type oid) pairs. A different shape is drift.
    """
    known, done, opened, changes = {}, [], None, []
    for data in messages:
        message = _Message(data)
        kind = message.take(1)
        if kind == b"B":
            require(opened is None, "invalid_stream")
            opened = message.number("q")
            message.take(12)
        elif kind == b"C":
            message.take(1)
            start, end = message.number("q"), message.number("q")
            message.take(8)
            require(start == opened and end > start, "invalid_stream")
            require(not done or start >= done[-1].end, "invalid_stream")
            done.append(Transaction(start, end, changes))
            opened, changes = None, []
        elif kind == b"R":
            oid = message.number("I")
            name = message.text() + "." + message.text()
            full = message.take(1) == b"f"
            columns = []
            for _ in range(message.number("h")):
                message.take(1)
                columns.append((message.text(), message.number("I")))
                message.take(4)
            require(relations.get(name) == columns, "schema_drift")
            require(full, "unsupported_replica_identity")
            known[oid] = name, columns
        elif kind in (b"Y", b"O"):  # Type names and origins carry no row data.
            continue
        elif kind == b"T":
            raise Denied("unsupported_truncate")
        elif kind in (b"I", b"U", b"D"):
            oid = message.number("I")
            require(opened is not None and oid in known, "invalid_stream")
            name, columns = known[oid]
            old = new = None
            if kind != b"I":
                require(message.take(1) == b"O", "unsupported_replica_identity")
                old = message.row(columns)
                require(... not in old.values(), "unsupported_replica_identity")
            if kind != b"D":
                require(message.take(1) == b"N", "invalid_stream")
                new = message.row(columns)
                for column, value in new.items():
                    if value is ...:
                        require(old is not None, "invalid_stream")
                        new[column] = old[column]
            changes.append((name, old, new))
        else:
            raise Denied("invalid_stream")
        require(message.at == len(message.data), "invalid_stream")
    require(opened is None, "invalid_stream")
    return done


# --- readers return every value as PostgreSQL text ---


def _relation(name):
    return sql.Identifier(*name.split("."))


def _names(columns, prefix=None):
    return sql.SQL(", ").join(
        sql.Identifier(prefix, name) if prefix else sql.Identifier(name) for name in columns
    )


def _marks(count):
    return sql.SQL(", ").join([sql.Placeholder()] * count)


class _Postgres:
    def __init__(self, db):
        self.db = db

    def _select(self, columns):
        return sql.SQL(", ").join(
            sql.SQL("{}::text").format(sql.Identifier("t", name)) for name in columns
        )

    def after(self, relation, columns, key, last, limit):
        # Qualified order columns. A bare name would sort by the text output column.
        where = sql.SQL("")
        if last is not None:
            where = sql.SQL("WHERE ({}) > ({})").format(_names(key, "t"), _marks(len(key)))
        query = sql.SQL("SELECT {} FROM {} t {} ORDER BY {} LIMIT {}").format(
            self._select(columns), _relation(relation), where, _names(key, "t"), limit
        )
        return self.db.execute(query, last or ()).fetchall()

    def at(self, relation, columns, key, keys):
        rows = []
        for first in range(0, len(keys), 1000):
            part = keys[first : first + 1000]
            match = sql.SQL("({})").format(_marks(len(key)))
            query = sql.SQL("SELECT {} FROM {} t WHERE ({}) IN ({})").format(
                self._select(columns),
                _relation(relation),
                _names(key, "t"),
                sql.SQL(", ").join([match] * len(part)),
            )
            rows += self.db.execute(query, [value for item in part for value in item]).fetchall()
        return rows

    def _one(self, query, relation, *columns):
        names = map(sql.Identifier, columns)
        return self.db.execute(sql.SQL(query).format(_relation(relation), *names)).fetchone()[0]

    def count(self, relation, column=None):
        if column is None:
            return self._one("SELECT count(*) FROM {0}", relation)
        return self._one("SELECT count({1}) FROM {0}", relation, column)

    def total(self, relation, column):
        return self._one("SELECT sum({1})::text FROM {0}", relation, column)

    def highest(self, relation, column):
        return self._one("SELECT max({1}) FROM {0}", relation, column)


def _quote(name):
    return ".".join('"' + part + '"' for part in name.split("."))


def _lite_text(value):
    if value is None or isinstance(value, str):
        return value
    return "\\x" + value.hex() if isinstance(value, bytes) else str(value)


class _Sqlite:
    """Names passed the plan pattern, so quoting is enough. Values are always bound."""

    def __init__(self, db):
        self.db = db

    def after(self, relation, columns, key, last, limit):
        names, order = ", ".join(map(_quote, columns)), ", ".join(map(_quote, key))
        where = f"WHERE ({order}) > ({', '.join('?' * len(key))})" if last else ""
        query = f"SELECT {names} FROM {_quote(relation)} {where} ORDER BY {order} LIMIT {limit}"
        return [tuple(map(_lite_text, row)) for row in self.db.execute(query, last or ())]

    def at(self, relation, columns, key, keys):
        where = " AND ".join(f"{_quote(name)} = ?" for name in key)
        query = f"SELECT {', '.join(map(_quote, columns))} FROM {_quote(relation)} WHERE {where}"
        return [
            tuple(map(_lite_text, row)) for item in keys for row in self.db.execute(query, item)
        ]

    def _one(self, expression, relation):
        return self.db.execute(f"SELECT {expression} FROM {_quote(relation)}").fetchone()[0]

    def count(self, relation, column=None):
        return self._one(f"count({_quote(column) if column else '*'})", relation)

    def total(self, relation, column):
        return _lite_text(self._one(f"sum({_quote(column)})", relation))

    def highest(self, relation, column):
        return self._one(f"max({_quote(column)})", relation)


def _same_value(value, kind):
    """Normalize spelling only. Used when source and target types differ."""
    if value is None:
        return None
    try:
        if kind == "boolean":
            return value in ("1", "t", "true")
        if kind in ("real", "double precision"):
            return repr(float(value))
        if kind.startswith("numeric"):
            number = Decimal(value)
            text = format(number, "f")
            text = text.rstrip("0").rstrip(".") if "." in text else text
            return text if number else "0"
    except (ValueError, InvalidOperation):
        pass
    return value


# --- PostgreSQL catalogs ---


def _rows(db, query, *params):
    return [list(row) for row in db.execute(query, params).fetchall()]


_CONSTRAINTS = """SELECT conname::text, pg_get_constraintdef(oid), CASE WHEN contype='f' THEN
  (SELECT n.nspname || '.' || c.relname FROM pg_class c JOIN pg_namespace n
   ON n.oid=c.relnamespace WHERE c.oid=confrelid) END,
  ARRAY(SELECT a.attname::text FROM unnest(conkey) WITH ORDINALITY k(num, place)
    JOIN pg_attribute a ON a.attrelid=conrelid AND a.attnum=k.num ORDER BY place),
  ARRAY(SELECT a.attname::text FROM unnest(confkey) WITH ORDINALITY k(num, place)
    JOIN pg_attribute a ON a.attrelid=confrelid AND a.attnum=k.num ORDER BY place)
FROM pg_constraint WHERE conrelid=%s ORDER BY conname"""
_SEQUENCES = """SELECT a.attname::text, s.seqrelid::bigint, s.seqincrement::text, s.seqmin::text,
  s.seqmax::text, s.seqcycle
FROM pg_sequence s JOIN (
  SELECT objid AS seq, refobjsubid AS num FROM pg_depend
  WHERE classid='pg_class'::regclass AND refclassid='pg_class'::regclass
    AND refobjid=%s AND refobjsubid > 0 AND deptype IN ('a','i')
  UNION
  SELECT d.refobjid, ad.adnum FROM pg_attrdef ad JOIN pg_depend d
    ON d.classid='pg_attrdef'::regclass AND d.objid=ad.oid
    AND d.refclassid='pg_class'::regclass WHERE ad.adrelid=%s
) used ON used.seq=s.seqrelid JOIN pg_attribute a ON a.attrelid=%s AND a.attnum=used.num
ORDER BY 1, 2"""
# Tables and sequences that nobody reviewed would otherwise be lost silently.
_STORED = """SELECT n.nspname || '.' || c.relname FROM pg_class c
JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE c.relkind IN ('r','p','f','S') AND c.relpersistence <> 't'
  AND n.nspname NOT IN ('pg_catalog','information_schema','bisim_stream','pg_toast')
  AND NOT (c.relkind='S' AND EXISTS (SELECT FROM pg_depend d WHERE
    (d.classid='pg_class'::regclass AND d.objid=c.oid AND d.deptype IN ('a','i'))
    OR (d.refclassid='pg_class'::regclass AND d.refobjid=c.oid
        AND d.classid='pg_attrdef'::regclass)))
ORDER BY 1"""


def _describe(db, relation):
    """Return the shape of one supported table. Everything else has its own refusal."""
    found = _rows(
        db,
        """SELECT c.oid::bigint, c.relkind::text, c.relpersistence::text, c.relreplident::text,
          c.relispartition, EXISTS(SELECT FROM pg_inherits
            WHERE inhrelid=c.oid OR inhparent=c.oid)
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname || '.' || c.relname = %s""",
        relation,
    )
    require(found, "missing_table")
    oid, kind, persistence, identity, partition, inherited = found[0]
    require(kind != "p" and not partition, "unsupported_partitioned")
    require(kind not in ("v", "m"), "unsupported_view")
    require(kind == "r", "unsupported_object")
    require(not inherited, "unsupported_inheritance")
    require(persistence == "p", "unsupported_unlogged")
    columns = _rows(
        db,
        """SELECT attname::text, atttypid::bigint, format_type(atttypid, atttypmod), attnum::int,
          attnotnull, attidentity::text, attgenerated::text, attcollation::bigint,
          (SELECT pg_get_expr(adbin, adrelid) FROM pg_attrdef
           WHERE adrelid=attrelid AND adnum=attnum)
        FROM pg_attribute WHERE attrelid=%s AND attnum > 0 AND NOT attisdropped
        ORDER BY attnum""",
        oid,
    )
    require(not any(column[6] for column in columns), "unsupported_generated_column")
    require(not any(column[2] == "oid" for column in columns), "unsupported_large_object")
    key = _rows(
        db,
        """SELECT a.attname::text, i.indimmediate FROM pg_index i
        CROSS JOIN unnest(i.indkey::int2[]) WITH ORDINALITY k(num, place)
        JOIN pg_attribute a ON a.attrelid=i.indrelid AND a.attnum=k.num
        WHERE i.indrelid=%s AND i.indisprimary AND k.place <= i.indnkeyatts ORDER BY k.place""",
        oid,
    )
    require(key, "unsupported_no_primary_key")
    require(all(immediate for _, immediate in key), "unsupported_deferrable_key")
    sequences = _rows(db, _SEQUENCES, oid, oid, oid)
    require(all(int(s[2]) > 0 and not s[5] for s in sequences), "unsupported_sequence")
    return {
        "oid": oid,
        "identity": identity,
        "columns": columns,
        "key": [name for name, _ in key],
        "constraints": _rows(db, _CONSTRAINTS, oid),
        "indexes": _rows(
            db,
            "SELECT pg_get_indexdef(indexrelid) FROM pg_index WHERE indrelid=%s ORDER BY 1",
            oid,
        ),
        "sequences": sequences,
    }


def _sequence(db, oid):
    """Return a quoted sequence name and its last value, or None before first use."""
    name = sql.SQL(db.execute("SELECT %s::oid::regclass::text", (oid,)).fetchone()[0])
    last, called = db.execute(
        sql.SQL("SELECT last_value, is_called FROM {}").format(name)
    ).fetchone()
    return name, last if called else None


# --- write fence ---


def _guarded(db, relations):
    count = db.execute(
        """SELECT count(*) FROM pg_trigger g JOIN pg_class c ON c.oid=g.tgrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE g.tgname='bisim_fence' AND g.tgenabled='O'
          AND g.tgfoid='bisim_stream.guard()'::regprocedure
          AND n.nspname || '.' || c.relname = ANY(%s)""",
        (list(relations),),
    ).fetchone()[0]
    return count == len(relations)


def _install_fence(db, relations, *, writable):
    """Keep an existing decision. Only a first installation uses ``writable``."""
    with db.transaction():
        db.execute(_STATE)
        db.execute(
            "INSERT INTO bisim_stream.authority VALUES (true, 1, %s) ON CONFLICT DO NOTHING",
            (writable,),
        )
        for relation in relations:
            if not _guarded(db, [relation]):
                db.execute(
                    sql.SQL(
                        "CREATE OR REPLACE TRIGGER bisim_fence BEFORE INSERT OR UPDATE OR DELETE"
                        " OR TRUNCATE ON {} FOR EACH STATEMENT"
                        " EXECUTE FUNCTION bisim_stream.guard()"
                    ).format(_relation(relation))
                )


def _granted(db, writer, relations):
    return any(
        db.execute(
            "SELECT has_table_privilege(%s::name, to_regclass(%s),"
            " 'INSERT, UPDATE, DELETE, TRUNCATE')",
            (writer, _relation(relation).as_string(db)),
        ).fetchone()[0]
        for relation in relations
    )


def authority(dsn):
    """Read the durable decision of one database: its epoch and whether it accepts writes."""
    with closing(_connect(dsn)) as db:
        try:
            row = db.execute("SELECT epoch, writable FROM bisim_stream.authority").fetchone()
        except psycopg.Error as error:
            raise Denied(_code(error)) from None
    require(row, "missing_authority")
    return {"epoch": row[0], "writable": row[1]}


# --- shared target side ---


def _code(error):
    """Server messages can contain row values. Only fixed codes leave this module."""
    for kind, code in (
        ((errors.LockNotAvailable, errors.DeadlockDetected), "lock_timeout"),
        (errors.IntegrityError, "apply_conflict"),
        ((errors.DataError, UnicodeError), "unsupported_value"),
        (errors.InsufficientPrivilege, "insufficient_privilege"),
        (psycopg.OperationalError, "database_unavailable"),
    ):
        if isinstance(error, kind):
            return code
    return "database_error"


def _connect(dsn, **kwargs):
    try:
        return psycopg.connect(
            dsn, autocommit=True, options=_SESSION, client_encoding="utf8", **kwargs
        )
    except psycopg.Error as error:
        raise Denied(_code(error)) from None


def _step(method):
    @functools.wraps(method)
    def run(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except Denied as error:
            code = str(error)
        except (psycopg.Error, sqlite3.Error, UnicodeError) as error:
            code = _code(error)
        if code in _RESEED:
            self._block(code)
        raise Denied(code)

    return run


_State = namedtuple(
    "_State",
    "number status reason seeded plan fingerprint source slot position fuzzy fence reconciled",
)


class _Transfer:
    """Durable state, keyed copy, reconciliation and write enablement on the target.

    ``hook`` receives "snapshot", "copied" and "applied" after the matching commit. Tests
    raise from it to interrupt the transfer at its most awkward moments.
    """

    def __init__(self, target, plan, *, name, writer, batch=500, hook=lambda stage: None):
        validate_plan(plan)
        require(isinstance(name, str) and re.fullmatch("[a-z0-9_]{1,30}", name), "invalid_name")
        require(type(batch) is int and 0 < batch <= 10_000, "invalid_batch")
        self.plan, self.name, self.writer = plan, name, writer
        self.batch, self.hook = batch, hook
        self.sources = [table["source"] for table in plan["tables"]]
        self.targets = [table["target"] for table in plan["tables"]]
        self.target = _connect(target)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self.target.close()

    # State

    def _current(self, *, lock=False):
        if not self.target.execute("SELECT to_regclass('bisim_stream.generation')").fetchone()[0]:
            return None
        row = self.target.execute(
            f"SELECT {', '.join(_State._fields)} FROM bisim_stream.generation WHERE name=%s"
            f" ORDER BY number DESC LIMIT 1{' FOR UPDATE' if lock else ''}",
            (self.name,),
        ).fetchone()
        if row is None:
            return None
        state = _State(*row)
        require(state.plan == digest(self.plan), "plan_changed")
        return state

    def _active(self, *allowed, lock=True):
        state = self._current(lock=lock)
        require(state is not None, "not_started")
        require(state.status != "blocked", state.reason)
        require(state.status != "enabled" or "enabled" in allowed, "writes_enabled")
        require(state.status in allowed, "not_ready")
        return state

    def _set(self, **values):
        names = sql.SQL(", ").join(sql.SQL("{}=%s").format(sql.Identifier(n)) for n in values)
        self.target.execute(
            sql.SQL(
                "UPDATE bisim_stream.generation SET {} WHERE name=%s AND number="
                "(SELECT max(number) FROM bisim_stream.generation WHERE name=%s)"
            ).format(names),
            [*values.values(), self.name, self.name],
        )

    def _block(self, code):
        try:
            state = self._current()
            if state and state.status in ("copying", "streaming"):
                self._set(status="blocked", reason=code)
        except (psycopg.Error, Denied):
            pass  # This call still refuses. The next one finds the cause again.

    @_step
    def status(self):
        state = self._current()
        if state is None:
            return {"status": "not_started"}
        return {
            "status": state.status,
            "reason": state.reason,
            "generation": state.number,
            "position": state.position,
            "reconciled": state.reconciled is not None and state.reconciled == state.position,
        }

    # Reviewed shape

    def _inspect(self):
        """Match the plan with both catalogs and return their combined fingerprint."""
        require_version(self.target.info.server_version)
        source, extra = self._describe_source()
        target = {name: _describe(self.target, name) for name in self.targets}
        specs = []
        for table in self.plan["tables"]:
            old, new = source[table["source"]], target[table["target"]]
            columns = table["columns"]
            old_types = {column[0]: column[2] for column in old["columns"]}
            new_types = {column[0]: column[2] for column in new["columns"]}
            require(set(columns) == set(old_types), "unmapped_column")
            require(set(columns.values()) == set(new_types), "unmapped_column")
            require([columns[name] for name in old["key"]] == new["key"], "key_mismatch")
            made = {columns[sequence[0]] for sequence in old["sequences"]}
            require(made <= {s[0] for s in new["sequences"]}, "generated_key_missing")
            names = old["key"] + [name for name in columns if name not in old["key"]]
            specs.append(
                {
                    "source": table["source"],
                    "target": table["target"],
                    "from": names,
                    "to": [columns[name] for name in names],
                    "key": len(old["key"]),
                    "types": [(old_types[name], new_types[columns[name]]) for name in names],
                    "old": old,
                    "new": new,
                }
            )
        self.links = self._links(source, target)
        self.specs = specs
        shape = json.dumps([source, extra, target], sort_keys=True)
        return hashlib.sha256(shape.encode()).hexdigest()

    def _links(self, source, target):
        """Collect foreign keys of both sides in target names, without duplicates."""
        mapping = {table["source"]: table for table in self.plan["tables"]}
        links = set()
        for name, shape in source.items():
            for _, _, parent, child, key in shape["constraints"]:
                if parent:
                    require(parent in mapping, "relation_outside_plan")
                    here, there = mapping[name], mapping[parent]
                    links.add(
                        (
                            here["target"],
                            tuple(here["columns"][column] for column in child),
                            there["target"],
                            tuple(there["columns"][column] for column in key),
                        )
                    )
        for name, shape in target.items():
            for _, _, parent, child, key in shape["constraints"]:
                if parent:
                    require(parent in self.targets, "relation_outside_plan")
                    links.add((name, tuple(child), parent, tuple(key)))
        return sorted(links)

    # Copy

    @_step
    def start(self):
        """Create or resume a generation and finish its copy."""
        state = self._current()
        if state and state.status not in ("creating", "retired"):
            state = self._active("copying", "streaming", "enabled", lock=False)
            require(not state.seeded, "seeded_stream")
            if state.status == "copying":
                self._resume(state)
            return self.status()
        self._inspect()
        self._prepare()
        _install_fence(self.target, self.targets, writable=False)
        require(not self._open(self.target, self.targets), "writer_not_closed")
        for relation in self.targets:
            require(not _Postgres(self.target).count(relation), "target_not_empty")
        if state is None or state.status == "retired":
            self._create(state.number + 1 if state else 1)
        self._seed()
        return self.status()

    def _create(self, number, seeded=False):
        self.target.execute(
            "INSERT INTO bisim_stream.generation(name, number, status, seeded, plan)"
            " VALUES (%s, %s, 'creating', %s, %s)",
            (self.name, number, seeded, digest(self.plan)),
        )

    def _open(self, db, relations):
        """Whether reviewed tables can accept an application write right now."""
        row = db.execute("SELECT writable FROM bisim_stream.authority").fetchone()
        closed = row == (False,) and _guarded(db, relations)
        return not closed or _granted(db, self.writer, relations)

    def _copy(self, reader):
        for spec in self.specs:
            row = self.target.execute(
                "SELECT last_key, done FROM bisim_stream.progress WHERE name=%s AND relation=%s"
                " AND number=(SELECT max(number) FROM bisim_stream.generation WHERE name=%s)",
                (self.name, spec["target"], self.name),
            ).fetchone()
            last, done = row or (None, False)
            key = spec["from"][: spec["key"]]
            while not done:
                rows = reader.after(spec["source"], spec["from"], key, last, self.batch)
                done = len(rows) < self.batch
                last = list(rows[-1][: spec["key"]]) if rows else last
                with self.target.transaction():
                    state = self._active("copying")
                    self._check(state)
                    self.target.execute("SET LOCAL session_replication_role=replica")
                    statement = sql.SQL("COPY {} ({}) FROM STDIN").format(
                        _relation(spec["target"]), _names(spec["to"])
                    )
                    with self.target.cursor() as cursor, cursor.copy(statement) as out:
                        for item in rows:
                            out.write_row(item)
                    self.target.execute(
                        "INSERT INTO bisim_stream.progress VALUES (%s,%s,%s,%s,%s,%s)"
                        " ON CONFLICT (name, number, relation) DO UPDATE SET"
                        " last_key=EXCLUDED.last_key, done=EXCLUDED.done,"
                        " copied=progress.copied+EXCLUDED.copied",
                        (
                            *(self.name, state.number, spec["target"]),
                            *(json.dumps(last), len(rows), done),
                        ),
                    )
                self.hook("copied")
        self._set(status="streaming")

    @_step
    def reseed(self):
        """Discard a generation explicitly. Never available once its writes were enabled."""
        state = self._current()
        require(state is not None, "not_started")
        require(state.status != "enabled", "writes_enabled")
        require(not state.seeded, "seeded_stream")
        require(not self._open(self.target, self.targets), "writer_not_closed")
        self._drop_source(state)
        with self.target.transaction():
            self.target.execute("SET LOCAL session_replication_role=replica")
            self.target.execute(
                sql.SQL("TRUNCATE {}").format(sql.SQL(", ").join(map(_relation, self.targets)))
            )
            self._set(status="retired")
        return self.start()

    # Apply one row

    def _where(self, spec):
        return sql.SQL("({}) = ({})").format(_names(spec["to"][: spec["key"]]), _marks(spec["key"]))

    def _insert(self, spec, row, *, replace=False):
        tail = sql.SQL("")
        if replace:
            action = sql.SQL("NOTHING")
            if rest := spec["to"][spec["key"] :]:
                action = sql.SQL("UPDATE SET {}").format(
                    sql.SQL(", ").join(
                        sql.SQL("{0}=EXCLUDED.{0}").format(sql.Identifier(name)) for name in rest
                    )
                )
            tail = sql.SQL("ON CONFLICT ({}) DO {}").format(
                _names(spec["to"][: spec["key"]]), action
            )
        self.target.execute(
            sql.SQL("INSERT INTO {} ({}) OVERRIDING SYSTEM VALUE VALUES ({}) {}").format(
                _relation(spec["target"]), _names(spec["to"]), _marks(len(row)), tail
            ),
            row,
        )

    def _delete(self, spec, key):
        return self.target.execute(
            sql.SQL("DELETE FROM {} WHERE {}").format(_relation(spec["target"]), self._where(spec)),
            key,
        ).rowcount

    # Reconcile

    @staticmethod
    def _row(spec, row):
        return tuple(
            value if old == new else _same_value(value, new)
            for value, (old, new) in zip(row, spec["types"], strict=True)
        )

    def _compare(self, reader):
        """Rows, relations and aggregates fail separately. Reports hold counts, not values."""
        target = _Postgres(self.target)
        rows, relations, aggregates = {}, {}, {}
        for spec in self.specs:
            size = spec["key"]
            seen = missing = changed = 0
            last = None
            while True:
                batch = reader.after(
                    spec["source"], spec["from"], spec["from"][:size], last, self.batch
                )
                found = target.at(
                    spec["target"], spec["to"], spec["to"][:size], [row[:size] for row in batch]
                )
                found = {row[:size]: row for row in (self._row(spec, row) for row in found)}
                for row in (self._row(spec, row) for row in batch):
                    other = found.get(row[:size])
                    missing += other is None
                    changed += other is not None and row != other
                seen += len(batch)
                if len(batch) < self.batch:
                    break
                last = list(batch[-1][:size])
            old, new = reader.count(spec["source"]), target.count(spec["target"])
            extra = new - (seen - missing)
            rows[spec["target"]] = {
                "source": old,
                "target": new,
                "missing": missing,
                "changed": changed,
                "extra": extra,
                "pass": seen == old and not (missing or changed or extra),
            }
            aggregates[spec["target"]] = self._aggregates(reader, target, spec)
        for child, columns, parent, key in self.links:
            query = sql.SQL(
                "SELECT count(*) FROM {} c WHERE ({}) IS NOT NULL"
                " AND NOT EXISTS (SELECT FROM {} p WHERE ({}) = ({}))"
            ).format(
                _relation(child),
                _names(columns, "c"),
                _relation(parent),
                _names(key, "p"),
                _names(columns, "c"),
            )
            orphans = self.target.execute(query).fetchone()[0]
            relations[f"{child}({','.join(columns)})"] = {"orphans": orphans, "pass": not orphans}
        return {
            "rows": rows,
            "relations": relations,
            "aggregates": aggregates,
            "pass": all(
                item["pass"] for part in (rows, relations, aggregates) for item in part.values()
            ),
        }

    def _aggregates(self, reader, target, spec):
        different = []
        for old, new, (kind, other) in zip(spec["from"], spec["to"], spec["types"], strict=True):
            same = reader.count(spec["source"], old) == target.count(spec["target"], new)
            # Floating sums depend on row order. Their rows are compared exactly instead.
            if other in ("smallint", "integer", "bigint") or (
                other.startswith("numeric") and kind.startswith("numeric")
            ):
                sums = reader.total(spec["source"], old), target.total(spec["target"], new)
                same = same and _same_value(sums[0], "numeric") == _same_value(sums[1], "numeric")
            if not same:
                different.append(new)
        return {"different": different, "pass": not different}

    def _advance_sequences(self, reader):
        """Move target sequences past all source history, even rolled back or unused values."""
        moved = {}
        for spec in self.specs:
            history = self._generated(spec)
            for column, oid, _, low, high, _ in spec["new"]["sequences"]:
                source = spec["from"][spec["to"].index(column)]
                used = [
                    _sequence(self.target, oid)[1],
                    history.get(source),
                    reader.highest(spec["source"], source),
                    _Postgres(self.target).highest(spec["target"], column),
                ]
                value = max((int(item) for item in used if item is not None), default=None)
                if value is not None and value >= int(low):
                    require(value < int(high), "sequence_exhausted")
                    self.target.execute("SELECT setval(%s::oid::regclass, %s, true)", (oid, value))
                moved[f"{spec['target']}.{column}"] = value
        return moved

    @_step
    def reconcile(self):
        """Compare both sides at the fenced position. Only a full pass permits writes."""
        with self.target.transaction():
            state = self._active("streaming")
            require(state.fence is not None and self._fenced(), "not_fenced")
            require(state.position >= max(state.fence, state.fuzzy), "not_drained")
            self._check(state, final=True)
            report = self._compare(self._reader())
            report["sequences"] = self._advance_sequences(self._reader()) if report["pass"] else {}
            report["position"] = state.position
            self._set(
                reconciled=state.position if report["pass"] else None, report=json.dumps(report)
            )
        return report

    @_step
    def enable_writes(self):
        """Transfer authority in one target transaction. Repetition does not transfer again."""
        with self.target.transaction():
            state = self._active("streaming", "enabled")
            epoch, writable = self.target.execute(
                "SELECT epoch, writable FROM bisim_stream.authority FOR UPDATE"
            ).fetchone()
            if state.status == "enabled":
                return {"epoch": epoch, "repeated": True}
            require(
                state.reconciled is not None and state.reconciled == state.position,
                "reconciliation_required",
            )
            require(self._fenced(), "not_fenced")
            self._check(state, final=True)
            require(not writable, "writer_not_closed")
            epoch = max(epoch, self._epoch())
            self.target.execute(
                "UPDATE bisim_stream.authority SET epoch=%s, writable=true", (epoch,)
            )
            role = sql.Identifier(self.writer)
            for spec in self.specs:
                self.target.execute(
                    sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON {} TO {}").format(
                        _relation(spec["target"]), role
                    )
                )
                for item in spec["new"]["sequences"]:
                    name = _sequence(self.target, item[1])[0]
                    self.target.execute(
                        sql.SQL("GRANT USAGE ON SEQUENCE {} TO {}").format(name, role)
                    )
            self._set(status="enabled")
        return {"epoch": epoch, "repeated": False}

    @_step
    def unfence(self):
        """Return authority to the source, unless the target already received it."""
        with self.target.transaction():
            # A blocked stream must still be able to give its source back.
            state = self._current(lock=True)
            require(state is not None, "not_started")
            require(state.status != "enabled", "writes_enabled")
            require(not self._open(self.target, self.targets), "writes_enabled")
            self._set(fence=None, reconciled=None)
        self._release()

    @_step
    def retire(self):
        """Release source resources. The target keeps its data and recorded history."""
        state = self._current()
        if state and state.status != "retired":
            self._drop_source(state)
            if state.status != "enabled":
                self._set(status="retired")


# --- PostgreSQL source ---


class Stream(_Transfer):
    """Snapshot plus committed changes from one PostgreSQL 17 database to another."""

    def __init__(self, source, target, plan, *, max_retained=64 * 2**20, max_changes=100_000, **kw):
        super().__init__(target, plan, **kw)
        self.dsn, self.max_retained, self.max_changes = source, max_retained, max_changes
        self.publication = f"bisim_{self.name}"
        try:
            self.source = _connect(source)
        except BaseException:
            self.target.close()
            raise

    def close(self):
        self.source.close()
        super().close()

    def _reader(self):
        return _Postgres(self.source)

    def _describe_source(self):
        require_version(self.source.info.server_version)
        for db in (self.source, self.target):
            encoding = db.execute("SELECT current_setting('server_encoding')").fetchone()[0]
            require(encoding == "UTF8", "unsupported_encoding")
        level = self.source.execute("SELECT current_setting('wal_level')").fetchone()[0]
        require(level == "logical", "logical_decoding_disabled")
        large = "SELECT EXISTS(SELECT FROM pg_largeobject_metadata)"
        require(not self.source.execute(large).fetchone()[0], "unsupported_large_object")
        shapes = {name: _describe(self.source, name) for name in self.sources}
        for shape in shapes.values():
            require(shape["identity"] == "f", "unsupported_replica_identity")
        stored = {row[0] for row in _rows(self.source, _STORED)}
        require(stored <= set(self.sources) | set(self.plan["excluded"]), "unreviewed_object")
        published = _rows(
            self.source,
            """SELECT schemaname || '.' || tablename, rowfilter, pubinsert, pubupdate, pubdelete,
              pubtruncate FROM pg_publication_tables JOIN pg_publication USING (pubname)
            WHERE pubname=%s ORDER BY 1""",
            self.publication,
        )
        return shapes, published

    def _check(self, state, final=False):
        """Verify slot continuity, retention and both catalogs. Return the confirmed offset."""
        row = self.source.execute(
            """SELECT (confirmed_flush_lsn - '0/0')::bigint, wal_status,
              invalidation_reason, (pg_current_wal_lsn() - restart_lsn)::bigint
            FROM pg_replication_slots WHERE slot_name=%s AND database=current_database()
              AND plugin='pgoutput'""",
            (state.slot,),
        ).fetchone()
        require(row is not None and state.source == self._identity(), "history_gap")
        confirmed, kept, invalid, retained = row
        require(kept != "lost" and invalid is None and retained is not None, "history_gap")
        require(confirmed is not None and confirmed <= state.position, "history_gap")
        require(retained <= self.max_retained, "retention_limit")
        try:
            fingerprint = self._inspect()
        except Denied:
            raise Denied("schema_drift") from None
        require(fingerprint == state.fingerprint, "schema_drift")
        if final:
            self._acknowledge(state.slot, confirmed, state.position)
            require(not self._peek(state, self._flushed(), 1), "not_drained")
        return confirmed

    def _identity(self):
        return self.source.execute(
            "SELECT system_identifier || '/' || timeline_id || '/' || current_database()"
            " FROM pg_control_system(), pg_control_checkpoint()"
        ).fetchone()[0]

    def _flushed(self):
        return self.source.execute(
            "SELECT (pg_current_wal_flush_lsn() - '0/0')::bigint"
        ).fetchone()[0]

    def _prepare(self):
        _install_fence(self.source, self.sources, writable=True)

    def _seed(self):
        """Create the slot without an open target transaction: the slot waits for writers."""
        state = self._current()
        slot = f"{self.publication}_{state.number}"
        self._drop_slot(slot)
        tables = sql.SQL(", ").join(map(_relation, self.sources))
        publication = sql.Identifier(self.publication)
        with self.source.transaction():
            self.source.execute(sql.SQL("DROP PUBLICATION IF EXISTS {}").format(publication))
            self.source.execute(
                sql.SQL("CREATE PUBLICATION {} FOR TABLE {}").format(publication, tables)
            )
        with (
            closing(_connect(self.dsn, replication="database")) as exporter,
            closing(_connect(self.dsn)) as reader,
        ):
            _, point, snapshot, _ = exporter.execute(
                sql.SQL("CREATE_REPLICATION_SLOT {} LOGICAL pgoutput (SNAPSHOT 'export')").format(
                    sql.Identifier(slot)
                )
            ).fetchone()
            reader.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
            reader.execute(sql.SQL("SET TRANSACTION SNAPSHOT {}").format(snapshot))
            # Column definitions cannot change while these locks last.
            reader.execute(sql.SQL("LOCK TABLE {} IN ACCESS SHARE MODE").format(tables))
            high, low = (int(part, 16) for part in point.split("/"))
            self._set(
                status="copying",
                fingerprint=self._inspect(),
                source=self._identity(),
                slot=slot,
                position=(high << 32) + low,
            )
            self.hook("snapshot")
            if not state.seeded:
                self._copy(_Postgres(reader))

    def _resume(self, state):
        """The exported snapshot died with its session. Later reads overlap the change log.

        Until the log passes that overlap, changes replace rows instead of expecting them.
        """
        with self.target.transaction():
            self._check(self._active("copying"))
        with closing(_connect(self.dsn)) as reader:
            reader.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
            # The statement takes the snapshot first, then reads the log position.
            overlap = reader.execute(
                "SELECT (pg_current_wal_insert_lsn() - '0/0')::bigint"
            ).fetchone()[0]
            self._set(fuzzy=overlap)
            self._copy(_Postgres(reader))

    @_step
    def start_inverse(self):
        """Capture a closed source whose rows already match a closed target. Copies nothing."""
        state = self._current()
        require(state is None or state.seeded, "not_seeded")
        if state and state.status not in ("creating", "copying", "retired"):
            self._active("streaming", "enabled", lock=False)
            return self.status()
        self._inspect()
        for db, relations in ((self.source, self.sources), (self.target, self.targets)):
            require(not self._open(db, relations), "not_fenced")
        if state is None or state.status == "retired":
            self._create(state.number + 1 if state else 1, seeded=True)
        self._seed()
        require(self._compare(self._reader())["pass"], "seed_mismatch")
        self._set(status="streaming")
        return self.status()

    # Change stream

    def _peek(self, state, upto, limit):
        try:
            return self.source.execute(
                """SELECT data FROM pg_logical_slot_peek_binary_changes(
                  %s::name, '0/0'::pg_lsn + %s::numeric, %s::int, 'proto_version', '1',
                  'publication_names', %s::text) LIMIT %s""",
                (state.slot, upto, limit, self.publication, self.max_changes + 1),
            ).fetchall()
        except (errors.ObjectNotInPrerequisiteState, errors.UndefinedObject):
            raise Denied("history_gap") from None

    def _acknowledge(self, slot, confirmed, position):
        if confirmed < position:
            try:
                self.source.execute(
                    "SELECT pg_replication_slot_advance(%s::name, '0/0'::pg_lsn + %s::numeric)",
                    (slot, position),
                )
            except (errors.ObjectNotInPrerequisiteState, errors.UndefinedObject):
                raise Denied("history_gap") from None

    @_step
    def apply(self):
        """Commit one bounded group of source transactions with its offset, then acknowledge."""
        with self.target.transaction():
            state = self._active("streaming")
            confirmed = self._check(state)
            self.target.execute("SET LOCAL session_replication_role=replica")
            upto = self._flushed()
            rows = self._peek(state, upto, self.batch)
            require(len(rows) <= self.max_changes, "transaction_limit")
            shapes = {
                spec["source"]: [(column[0], column[1]) for column in spec["old"]["columns"]]
                for spec in self.specs
            }
            position, applied, skipped = state.position, 0, 0
            for item in decode((row[0] for row in rows), shapes):
                if item.end <= state.position:
                    skipped += 1
                    continue
                for change in item.changes:
                    self._change(*change, replace=item.start <= state.fuzzy)
                position = item.end
                applied += 1
            drained = len(rows) < self.batch
            if drained:
                position = max(position, upto)
            if position > state.position:
                self._set(position=position, reconciled=None)
        self.hook("applied")
        self._acknowledge(state.slot, confirmed, position)
        return {"applied": applied, "skipped": skipped, "position": position, "drained": drained}

    def _change(self, relation, old, new, *, replace):
        spec = next(spec for spec in self.specs if spec["source"] == relation)
        before, after = (row and [row[name] for name in spec["from"]] for row in (old, new))
        size = spec["key"]
        if replace:
            if before and (after is None or before[:size] != after[:size]):
                self._delete(spec, before[:size])
            if after:
                self._insert(spec, after, replace=True)
        elif before is None:
            self._insert(spec, after)
        elif after is None:
            require(self._delete(spec, before[:size]) == 1, "apply_conflict")
        else:
            # Unchanged columns stay out: an ALWAYS identity refuses even its own value.
            changed = [
                (name, value)
                for name, was, value in zip(spec["to"], before, after, strict=True)
                if was != value
            ]
            if changed:
                query = sql.SQL("UPDATE {} SET {} WHERE {}").format(
                    _relation(spec["target"]),
                    sql.SQL(", ").join(
                        sql.SQL("{}=%s").format(sql.Identifier(name)) for name, _ in changed
                    ),
                    self._where(spec),
                )
                values = [value for _, value in changed] + before[:size]
                require(self.target.execute(query, values).rowcount == 1, "apply_conflict")

    @_step
    def drain(self):
        """Apply everything committed before this call."""
        goal, applied, skipped = self._flushed(), 0, 0
        while True:
            result = self.apply()
            applied += result["applied"]
            skipped += result["skipped"]
            if result["position"] >= goal:
                return {"applied": applied, "skipped": skipped, "position": result["position"]}

    @_step
    def monitor(self):
        """Report lag and retained log bytes. Past the limit every later batch is refused."""
        state = self._active("copying", "streaming", lock=False)
        row = self.source.execute(
            """SELECT (pg_current_wal_lsn() - confirmed_flush_lsn)::bigint,
              (pg_current_wal_lsn() - restart_lsn)::bigint, wal_status, safe_wal_size
            FROM pg_replication_slots WHERE slot_name=%s""",
            (state.slot,),
        ).fetchone()
        require(row is not None and row[2] != "lost" and row[1] is not None, "history_gap")
        return {
            "lag_bytes": row[0],
            "retained_bytes": row[1],
            "limit_bytes": self.max_retained,
            "within_limit": row[1] <= self.max_retained,
            "wal_status": row[2],
            "safe_wal_size": row[3],
        }

    # Authority

    @_step
    def fence(self):
        """Reject source writes in the database, after every admitted transaction ends."""
        self._active("streaming", lock=False)
        with self.source.transaction():
            row = self.source.execute(
                "SELECT writable FROM bisim_stream.authority FOR UPDATE"
            ).fetchone()
            require(row is not None and _guarded(self.source, self.sources), "fence_missing")
            if row[0]:
                self.source.execute(
                    "UPDATE bisim_stream.authority SET writable=false, epoch=epoch+1"
                )
            for relation in self.sources:
                self.source.execute(
                    sql.SQL("REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON {} FROM {}").format(
                        _relation(relation), sql.Identifier(self.writer)
                    )
                )
            require(not _granted(self.source, self.writer, self.sources), "writer_privileged")
        self._set(fence=self._flushed(), reconciled=None)
        return {"epoch": self._epoch()}

    def _fenced(self):
        return not self._open(self.source, self.sources)

    def _epoch(self):
        return self.source.execute("SELECT epoch FROM bisim_stream.authority").fetchone()[0]

    def _release(self):
        with self.source.transaction():
            self.source.execute(
                "UPDATE bisim_stream.authority SET writable=true, epoch=epoch+1 WHERE NOT writable"
            )
            for relation in self.sources:
                self.source.execute(
                    sql.SQL("GRANT INSERT, UPDATE, DELETE ON {} TO {}").format(
                        _relation(relation), sql.Identifier(self.writer)
                    )
                )

    def _generated(self, spec):
        values = {}
        for column, oid, *_ in spec["old"]["sequences"]:
            last = _sequence(self.source, oid)[1]
            if last is not None:
                values[column] = max(last, values.get(column, last))
        return values

    def _drop_slot(self, slot):
        self.source.execute(
            "SELECT pg_drop_replication_slot(slot_name) FROM pg_replication_slots"
            " WHERE slot_name=%s AND database=current_database()",
            (slot,),
        )

    def _drop_source(self, state):
        self._drop_slot(state.slot or f"{self.publication}_{state.number}")
        self.source.execute(
            sql.SQL("DROP PUBLICATION IF EXISTS {}").format(sql.Identifier(self.publication))
        )


# --- SQLite source ---


def _connect_lite(path, *, write=False):
    path = Path(path)
    require(path.is_file(), "source_unavailable")
    return sqlite3.connect(
        f"{path.resolve().as_uri()}?mode={'rw' if write else 'ro'}",
        uri=True,
        timeout=30,
        isolation_level=None,
    )


def _file_digest(path):
    found = hashlib.sha256()
    with open(path, "rb") as file:
        while block := file.read(2**20):
            found.update(block)
    return found.hexdigest()


def sqlite_backup(live, copy):
    """Take a transactionally consistent online copy and return its digest."""
    Path(copy).unlink(missing_ok=True)
    with closing(_connect_lite(live)) as source, closing(sqlite3.connect(copy)) as target:
        source.backup(target)
        # A standalone file: no journal may be needed to read the copy.
        target.execute("PRAGMA journal_mode=DELETE")
        require(target.execute("PRAGMA integrity_check").fetchone() == ("ok",), "backup_damaged")
    return _file_digest(copy)


def _triggers(relations):
    return {
        f"bisim_fence_{relation.split('.')[1]}_{action.lower()}": (relation.split(".")[1], action)
        for relation in relations
        for action in ("INSERT", "UPDATE", "DELETE")
    }


def sqlite_freeze(live, relations):
    """Make every later write fail in the database file itself, for every process."""
    with closing(_connect_lite(live, write=True)) as db:
        db.execute("BEGIN IMMEDIATE")
        for name, (table, action) in _triggers(relations).items():
            db.execute(
                f'CREATE TRIGGER IF NOT EXISTS "{name}" BEFORE {action} ON "{table}"'
                " BEGIN SELECT RAISE(ABORT, 'bisim_fenced'); END"
            )
        db.execute("COMMIT")


def sqlite_frozen(live, relations):
    with closing(_connect_lite(live)) as db:
        found = db.execute("SELECT name FROM sqlite_master WHERE type='trigger'").fetchall()
    return set(_triggers(relations)) <= {row[0] for row in found}


def sqlite_thaw(live, relations):
    with closing(_connect_lite(live, write=True)) as db:
        db.execute("BEGIN IMMEDIATE")
        for name in _triggers(relations):
            db.execute(f'DROP TRIGGER IF EXISTS "{name}"')
        db.execute("COMMIT")


def _describe_sqlite(db, relation):
    """Same layout as the PostgreSQL description, limited to what the transfer reads."""
    table = _quote(relation.split(".")[1])
    columns = db.execute(f"PRAGMA table_xinfo({table})").fetchall()
    require(not any(column[6] for column in columns), "unsupported_generated_column")

    def primary(rows):
        return [column for column in sorted(rows, key=lambda c: c[5]) if column[5]]

    key = primary(columns)
    require(key, "unsupported_no_primary_key")
    # Other affinities treat a stored number and its text as different values.
    require(all(re.search("INT|CHAR|CLOB|TEXT", c[2].upper()) for c in key), "unsupported_key")
    empty = " OR ".join(f"{_quote(column[1])} IS NULL" for column in key)
    require(
        not db.execute(f"SELECT 1 FROM {table} WHERE {empty} LIMIT 1").fetchone(),
        "unsupported_key",
    )
    links = {}
    for row in db.execute(f"PRAGMA foreign_key_list({table})"):
        links.setdefault(row[0], []).append(row)
    constraints = []
    for number, rows in sorted(links.items()):
        names = [row[4] for row in rows]
        if names[0] is None:
            parent = db.execute("SELECT * FROM pragma_table_xinfo(?)", (rows[0][2],)).fetchall()
            names = [column[1] for column in primary(parent)]
        constraints.append([str(number), "", f"main.{rows[0][2]}", [row[3] for row in rows], names])
    generated = len(key) == 1 and key[0][2].upper() == "INTEGER"
    return {
        "columns": [[column[1], 0, "sqlite " + column[2]] for column in columns],
        "key": [column[1] for column in key],
        "constraints": constraints,
        "sequences": [[key[0][1]]] if generated else [],
    }


class SqliteTransfer(_Transfer):
    """Load an online backup, freeze the live file, then catch up and reconcile again."""

    def __init__(self, live, copy, target, plan, **kw):
        super().__init__(target, plan, **kw)
        self.live, self.backup = live, copy
        try:
            self.source = _connect_lite(live)
        except BaseException:
            self.target.close()
            raise

    def close(self):
        self.source.close()
        super().close()

    def _reader(self):
        """Reconciliation always reads the live file, never the earlier backup."""
        return _Sqlite(self.source)

    def _describe_source(self):
        schema = self.source.execute(
            "SELECT type, name, sql FROM sqlite_master"
            r" WHERE name NOT LIKE 'bisim\_fence\_%' ESCAPE '\' ORDER BY type, name"
        ).fetchall()
        kinds = {f"main.{name}": kind for kind, name, _ in schema if kind in ("table", "view")}
        for relation in self.sources:
            require(relation in kinds, "missing_table")
            require(kinds[relation] == "table", "unsupported_view")
        stored = {
            name
            for name, kind in kinds.items()
            if kind == "table" and not name.startswith("main.sqlite_")
        }
        require(stored <= set(self.sources) | set(self.plan["excluded"]), "unreviewed_object")
        shapes = {name: _describe_sqlite(self.source, name) for name in self.sources}
        return shapes, [list(row) for row in schema]

    def _check(self, state, final=False):
        try:
            fingerprint = self._inspect()
        except Denied:
            raise Denied("schema_drift") from None
        require(fingerprint == state.fingerprint, "schema_drift")

    def _prepare(self):
        pass

    def _seed(self):
        identity = sqlite_backup(self.live, self.backup)
        self._set(status="copying", fingerprint=self._inspect(), source=identity, position=0)
        self.hook("snapshot")
        self._load()

    def _load(self):
        with closing(_connect_lite(self.backup)) as db:
            self._copy(_Sqlite(db))

    def _resume(self, state):
        path = Path(self.backup)
        require(path.is_file() and _file_digest(path) == state.source, "history_gap")
        with self.target.transaction():
            self._check(self._active("copying"))
        self._load()

    @_step
    def fence(self):
        self._active("streaming", lock=False)
        sqlite_freeze(self.live, self.sources)
        self._set(fence=1, reconciled=None)
        return {"epoch": self._epoch()}

    @_step
    def drain(self):
        """Bring writes made after the backup from the frozen file. Safe to repeat."""
        require(self._fenced(), "not_fenced")
        self._check(self._active("streaming", lock=False))
        old, new = (self._reader(), "source", "from"), (_Postgres(self.target), "target", "to")
        # Removing rows first frees their unique values.
        late = sum(self._catch_up(spec, new, old, remove=True) for spec in self.specs)
        late += sum(self._catch_up(spec, old, new, remove=False) for spec in self.specs)
        self._set(position=1, reconciled=None)
        return {"applied": late, "skipped": 0, "position": 1}

    def _catch_up(self, spec, here, there, *, remove):
        size, last, late = spec["key"], None, 0
        while True:
            reader, side, names = here
            rows = reader.after(spec[side], spec[names], spec[names][:size], last, self.batch)
            reader, side, names = there
            found = reader.at(
                spec[side], spec[names], spec[names][:size], [row[:size] for row in rows]
            )
            found = {row[:size]: row for row in (self._row(spec, row) for row in found)}
            with self.target.transaction():
                self._active("streaming")
                self.target.execute("SET LOCAL session_replication_role=replica")
                for row in rows:
                    value = self._row(spec, row)
                    other = found.get(value[:size])
                    if remove and other is None:
                        late += self._delete(spec, row[:size])
                    elif not remove and other != value:
                        self._insert(spec, row, replace=True)
                        late += 1
            if len(rows) < self.batch:
                return late
            last = list(rows[-1][:size])

    def _fenced(self):
        return sqlite_frozen(self.live, self.sources)

    def _epoch(self):
        return 1

    def _release(self):
        sqlite_thaw(self.live, self.sources)

    def _generated(self, spec):
        columns = [item[0] for item in spec["old"]["sequences"]]
        counted = "SELECT 1 FROM sqlite_master WHERE name='sqlite_sequence'"
        if not columns or not self.source.execute(counted).fetchone():
            return {}
        row = self.source.execute(
            "SELECT seq FROM sqlite_sequence WHERE name=?", (spec["source"].split(".")[1],)
        ).fetchone()
        return {columns[0]: row[0]} if row else {}

    def _drop_source(self, state):
        Path(self.backup).unlink(missing_ok=True)
