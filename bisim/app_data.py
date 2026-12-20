"""Application data: schema inference, delivered DDL and importer, four-way execution, recovery.

The module never reads data through an application. It opens SQLite files read-only, separates
declared evidence from inference, installs the delivered schema only on blank storage and checks
the installation by inferring it again. Four-way execution compares two independent reference
histories (R1, R2), the candidate on its own blank factory (T) and the candidate on data imported
by the delivered migrator (M), then classifies each difference for the repair loop.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from . import pilot_journeys as pj

SCHEMA_VERSION = "app-data-schema/v1"
ACTIONS = ("NO ACTION", "RESTRICT", "CASCADE", "SET NULL", "SET DEFAULT")
# Repair route for each classification code. None means no repair is needed.
ROUTES = {
    "matched": None,
    "infrastructure": "blocked",
    "reference_divergent": "blocked",
    "incomplete": "blocked",
    "target_only": "setup_or_app",
    "migrated_only": "mapping_or_history",
    "shared_schema": "ddl_repair",
    "shared": "app_repair",
    "invariant": "app_repair",
}
SCHEMA_ERROR = re.compile(
    r"constraint failed|no such (?:table|column)|has no column named|datatype mismatch"
    r"|table \w+ has \d+ columns"
)
_UTC = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z$")
_RANDOM = re.compile(
    r"\b(?:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{32})\b"
)
_OWNER_NAMES = ("owner_id", "user_id", "author_id", "account_id")
_CREDENTIAL = re.compile(r"password|passwd|pass_hash|secret_hash", re.IGNORECASE)


class DataError(RuntimeError):
    pass


def _q(name):
    return '"' + str(name).replace('"', '""') + '"'


def _connect_ro(path):
    path = Path(path)
    if not path.is_file():
        raise DataError("database_missing")
    try:
        return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
    except sqlite3.Error as error:
        raise DataError("database_unreadable") from error


def _type_class(declared):
    """SQLite affinity of a declared type, keeping numeric precision when declared."""
    text = (declared or "").upper()
    if "INT" in text:
        return "integer"
    if any(part in text for part in ("CHAR", "CLOB", "TEXT")):
        return "text"
    if not text or "BLOB" in text:
        return "blob"
    if any(part in text for part in ("REAL", "FLOA", "DOUB")):
        return "real"
    match = re.search(r"\((\d+)\s*(?:,\s*(\d+))?\)", text)
    return f"numeric({match.group(1)},{match.group(2) or 0})" if match else "numeric"


def _checks(sql):
    out, upper = [], sql.upper()
    for match in re.finditer(r"\bCHECK\s*\(", upper):
        depth, start = 1, match.end()
        for index in range(start, len(sql)):
            depth += {"(": 1, ")": -1}.get(sql[index], 0)
            if depth == 0:
                out.append(" ".join(sql[start:index].split()))
                break
    return out


# ---- Inference ---------------------------------------------------------------------------


def _declared(db, table, sql):
    columns = [
        {
            "name": name,
            "type": declared or "",
            "class": _type_class(declared),
            "not_null": bool(notnull),
            "default": default,
            "pk": pk,
        }
        for _, name, declared, notnull, default, pk, hidden in db.execute(
            f"PRAGMA table_xinfo({_q(table)})"
        )
        if not hidden
    ]
    primary = [c["name"] for c in sorted(columns, key=lambda c: c["pk"]) if c["pk"]]
    rowid = len(primary) == 1 and next(c for c in columns if c["pk"])["type"].upper() == "INTEGER"
    unique, indexes = [], []
    for _, name, is_unique, origin, _partial in db.execute(f"PRAGMA index_list({_q(table)})"):
        cols = [row[2] for row in db.execute(f"PRAGMA index_info({_q(name)})")]
        if origin == "u":
            unique.append(cols)
        elif origin == "c":
            indexes.append({"name": name, "columns": cols, "unique": bool(is_unique)})
    keys = {}
    for _id, _seq, target, source, to, on_update, on_delete, _match in db.execute(
        f"PRAGMA foreign_key_list({_q(table)})"
    ):
        item = keys.setdefault(
            _id,
            {"columns": [], "table": target, "references": [], "on_delete": on_delete},
        )
        item["on_update"] = on_update
        item["columns"].append(source)
        item["references"].append(to)
    return {
        "columns": columns,
        "primary_key": primary,
        "generated_key": rowid,
        "autoincrement": bool(re.search(r"\bAUTOINCREMENT\b", sql, re.IGNORECASE)),
        "unique": sorted(unique),
        "indexes": sorted(indexes, key=lambda i: i["name"]),
        "foreign_keys": [keys[k] for k in sorted(keys)],
        "checks": _checks(sql),
    }


def _resolve_references(tables):
    for spec in tables.values():
        for key in spec["foreign_keys"]:
            target = tables.get(key["table"], {}).get("primary_key", [])
            key["references"] = [
                r or (target[i] if i < len(target) else None)
                for i, r in enumerate(key["references"])
            ]


def _values(db, table, column, limit=1000):
    return [
        row[0]
        for row in db.execute(
            f"SELECT {_q(column)} FROM {_q(table)} WHERE {_q(column)} IS NOT NULL LIMIT {limit}"
        )
    ]


def _infer(db, tables):
    """Inference from names and values. Never installed as constraints."""
    kinds, relationships, owners, sessions = {}, [], {}, []
    singular = {name.rstrip("s"): name for name in tables}
    declared = {(t, c) for t, s in tables.items() for k in s["foreign_keys"] for c in k["columns"]}
    for table, spec in tables.items():
        names = [c["name"] for c in spec["columns"]]
        for column in spec["columns"]:
            name, values = column["name"], _values(db, table, column["name"])
            where = f"{table}.{name}"
            if (
                column["class"] == "text"
                and values
                and all(isinstance(v, str) and _UTC.match(v) for v in values)
            ):
                kinds[where] = "timestamp_utc"
            elif (
                column["class"] == "integer"
                and values
                and set(values) <= {0, 1}
                and not name.endswith("_id")
                and name != "id"
            ):
                kinds[where] = "flag"
            if _CREDENTIAL.search(name):
                kinds[where] = "credential_hash"
            if not name.endswith("_id") or name == "id":
                continue
            stem = name[:-3]
            target = "users" if name in _OWNER_NAMES and "users" in tables else singular.get(stem)
            if not target or tables[target]["primary_key"] != ["id"]:
                continue
            known = {row[0] for row in db.execute(f"SELECT id FROM {_q(target)}")}
            orphans = sum(1 for v in values if v not in known)
            relationships.append(
                {
                    "from": where,
                    "to": f"{target}.id",
                    "basis": "declared" if (table, name) in declared else "name_and_values",
                    "orphans": orphans,
                }
            )
            if name in _OWNER_NAMES and target == "users":
                owners[table] = name
        if re.search(r"session", table, re.IGNORECASE) and any(
            n in ("token", "sid", "session_id") for n in names
        ):
            sessions.append(table)
            kinds.update({f"{table}.{n}": "session_token" for n in names if n in ("token", "sid")})
    return {
        "kinds": dict(sorted(kinds.items())),
        "relationships": relationships,
        "owners": owners,
        "session_tables": sorted(sessions),
    }


def infer(sqlite_path) -> dict:
    """Schema of a SQLite file: declared evidence in `tables`, name/value inference apart."""
    db = _connect_ro(sqlite_path)
    try:
        rows = db.execute(
            "SELECT name, sql FROM sqlite_master WHERE type = 'table'"
            " AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
        tables = {name: _declared(db, name, sql or "") for name, sql in rows}
        _resolve_references(tables)
        # Views and triggers are SQLite program text: copied as declared, never inferred.
        programs = [
            row[0]
            for row in db.execute(
                "SELECT sql FROM sqlite_master WHERE type IN ('view', 'trigger')"
                " ORDER BY type DESC, rowid"
            )
        ]
        sequences = {}
        if db.execute("SELECT 1 FROM sqlite_master WHERE name = 'sqlite_sequence'").fetchone():
            sequences = dict(db.execute("SELECT name, seq FROM sqlite_sequence ORDER BY name"))
        return {
            "version": SCHEMA_VERSION,
            "tables": tables,
            **({"programs": programs} if programs else {}),
            "inferred": _infer(db, tables),
            "observed": {
                "sequences": sequences,
                "rows": {
                    t: db.execute(f"SELECT COUNT(*) FROM {_q(t)}").fetchone()[0] for t in tables
                },
            },
        }
    except sqlite3.Error as error:
        raise DataError("schema_unreadable") from error
    finally:
        db.close()


def order(schema) -> list:
    """Tables in declared dependency order, then by name."""
    tables = schema["tables"]
    done, out = set(), []

    def visit(name, path=()):
        if name in done or name in path or name not in tables:
            return
        for key in tables[name]["foreign_keys"]:
            visit(key["table"], (*path, name))
        done.add(name)
        out.append(name)

    for name in sorted(tables):
        visit(name)
    return out


def _cell(value):
    return value.hex() if isinstance(value, bytes) else value


def project(sqlite_path, schema=None) -> dict:
    """Read-only, deterministic projection of every table ordered by key. Never through the app."""
    schema = schema or infer(sqlite_path)
    db = _connect_ro(sqlite_path)
    try:
        out = {}
        for table in order(schema):
            spec = schema["tables"][table]
            names = [c["name"] for c in spec["columns"]]
            keys = spec["primary_key"] or names
            rows = db.execute(
                f"SELECT {', '.join(map(_q, names))} FROM {_q(table)}"
                f" ORDER BY {', '.join(map(_q, keys))}"
            )
            out[table] = [dict(zip(names, map(_cell, row), strict=True)) for row in rows]
        sequences = {}
        if db.execute("SELECT 1 FROM sqlite_master WHERE name = 'sqlite_sequence'").fetchone():
            sequences = dict(db.execute("SELECT name, seq FROM sqlite_sequence ORDER BY name"))
        return {"tables": out, "sequences": sequences}
    except sqlite3.Error as error:
        raise DataError("projection_failed") from error
    finally:
        db.close()


def digest(value) -> str:
    return hashlib.sha256(pj.canonical(value)).hexdigest()


# ---- Delivered DDL and installation --------------------------------------------------------


def _pg_type(column, kind):
    if kind == "timestamp_utc":
        return "timestamptz"
    cls = column["class"]
    if cls == "integer":
        return "bigint"
    if cls.startswith("numeric"):
        return cls
    return {"text": "text", "real": "double precision", "blob": "bytea"}[cls]


def ddl(schema, dialect="sqlite") -> list:
    """Statements that create the delivered schema from its structured form (not copied SQL)."""
    if dialect not in ("sqlite", "postgres"):
        raise DataError("unsupported_dialect")
    kinds = schema.get("inferred", {}).get("kinds", {})
    statements, indexes = [], []
    for table in order(schema):
        spec = schema["tables"][table]
        parts = []
        for column in spec["columns"]:
            name = column["name"]
            generated = spec["generated_key"] and spec["primary_key"] == [name]
            if dialect == "sqlite":
                line = f"{_q(name)} {column['type']}".rstrip()
                if generated:
                    line += " PRIMARY KEY" + (" AUTOINCREMENT" if spec["autoincrement"] else "")
            else:
                line = f"{_q(name)} {_pg_type(column, kinds.get(f'{table}.{name}'))}"
                if generated:
                    line += " GENERATED BY DEFAULT AS IDENTITY"
            if column["not_null"] and not (generated and dialect == "sqlite"):
                line += " NOT NULL"
            if column["default"] is not None:
                line += f" DEFAULT {column['default']}"
            parts.append(line)
        if spec["primary_key"] and not (spec["generated_key"] and dialect == "sqlite"):
            parts.append(f"PRIMARY KEY ({', '.join(map(_q, spec['primary_key']))})")
        parts += [f"UNIQUE ({', '.join(map(_q, cols))})" for cols in spec["unique"]]
        for key in spec["foreign_keys"]:
            parts.append(
                f"FOREIGN KEY ({', '.join(map(_q, key['columns']))}) REFERENCES {_q(key['table'])}"
                f" ({', '.join(map(_q, key['references']))}) ON DELETE {key['on_delete']}"
            )
        parts += [f"CHECK ({check})" for check in spec["checks"]]
        statements.append(f"CREATE TABLE {_q(table)} (\n  " + ",\n  ".join(parts) + "\n)")
        for index in spec["indexes"]:
            indexes.append(
                f"CREATE {'UNIQUE ' if index['unique'] else ''}INDEX {_q(index['name'])}"
                f" ON {_q(table)} ({', '.join(map(_q, index['columns']))})"
            )
    return statements + indexes


def _default(value):
    if value is None:
        return None
    text = re.sub(r"::[a-z ]+(?:\(\d+(?:,\d+)?\))?", "", str(value)).strip()
    while text.startswith("(") and text.endswith(")"):
        text = text[1:-1].strip()
    return text.upper() if re.fullmatch(r"[A-Za-z_]+", text) else text


def shape(schema, *, dialect="sqlite") -> dict:
    """Dialect-neutral comparable form of the declared schema."""
    kinds = schema.get("inferred", {}).get("kinds", {})
    out = {}
    for table, spec in schema["tables"].items():
        columns = []
        for c in spec["columns"]:
            cls = c["class"]
            if dialect == "postgres" and kinds.get(f"{table}.{c['name']}") == "timestamp_utc":
                cls = "timestamp"
            generated = spec["generated_key"] and spec["primary_key"] == [c["name"]]
            # PostgreSQL keys are never null. SQLite allows null in non-integer keys.
            required = c["not_null"] or generated or c["name"] in spec["primary_key"]
            columns.append([c["name"], cls, required, _default(c["default"])])
        out[table] = {
            "columns": columns,
            "primary_key": spec["primary_key"],
            "generated_key": spec["generated_key"],
            "unique": sorted(spec["unique"]),
            "indexes": sorted([i["columns"], i["unique"]] for i in spec["indexes"]),
            "foreign_keys": sorted(
                [k["columns"], k["table"], k["references"], k["on_delete"]]
                for k in spec["foreign_keys"]
            ),
            "checks": len(spec["checks"]) if dialect == "postgres" else spec["checks"],
        }
        if dialect == "sqlite":
            out[table]["autoincrement"] = spec["autoincrement"]
    return out


def _differences(expected, actual, prefix=""):
    out = []
    for key in sorted(set(expected) | set(actual)):
        a, b = expected.get(key), actual.get(key)
        if isinstance(a, dict) and isinstance(b, dict):
            out += _differences(a, b, f"{prefix}{key}.")
        elif a != b:
            out.append({"path": f"{prefix}{key}", "expected": a, "actual": b})
    return out


def _sqlite_install(schema, target, rows):
    target = Path(target)
    if target.exists() and target.stat().st_size:
        raise DataError("target_not_blank")
    db = sqlite3.connect(target, isolation_level=None)
    try:
        db.executescript(";\n".join(ddl(schema, "sqlite")) + ";")
        if rows:
            db.execute("BEGIN")
            _sqlite_rows(db, schema, rows)
            db.execute("COMMIT")
    finally:
        db.close()
    found = infer(target)
    return found, found["observed"]["sequences"], project(target, found) if rows else None


def _sqlite_rows(db, schema, rows):
    for table in order(schema):
        for row in rows.get("tables", {}).get(table, []):
            names = list(row)
            db.execute(
                f"INSERT INTO {_q(table)} ({', '.join(map(_q, names))})"
                f" VALUES ({', '.join('?' * len(names))})",
                [row[n] for n in names],
            )
    for table, seq in rows.get("sequences", {}).items():
        if schema["tables"].get(table, {}).get("autoincrement"):
            db.execute("DELETE FROM sqlite_sequence WHERE name = ?", (table,))
            db.execute("INSERT INTO sqlite_sequence(name, seq) VALUES (?, ?)", (table, seq))


_PG_COLUMNS = """SELECT json_agg(json_build_array(table_name, column_name, data_type,
  is_nullable, column_default, is_identity, numeric_precision, numeric_scale)
  ORDER BY table_name, ordinal_position) FROM information_schema.columns
  WHERE table_schema = 'work'"""
_PG_CONSTRAINTS = """SELECT json_agg(json_build_array(c.conrelid::regclass::text, c.contype,
  (SELECT json_agg(a.attname ORDER BY k.i) FROM unnest(c.conkey) WITH ORDINALITY k(n, i)
     JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = k.n),
  c.confrelid::regclass::text,
  (SELECT json_agg(a.attname ORDER BY k.i) FROM unnest(c.confkey) WITH ORDINALITY k(n, i)
     JOIN pg_attribute a ON a.attrelid = c.confrelid AND a.attnum = k.n),
  c.confdeltype, pg_get_constraintdef(c.oid)) ORDER BY c.conname)
  FROM pg_constraint c WHERE c.connamespace = 'work'::regnamespace"""
_PG_INDEXES = """SELECT json_agg(json_build_array(t.relname, i.relname, x.indisunique,
  (SELECT json_agg(a.attname ORDER BY k.i) FROM unnest(x.indkey::int2[]) WITH ORDINALITY k(n, i)
     JOIN pg_attribute a ON a.attrelid = x.indrelid AND a.attnum = k.n)) ORDER BY i.relname)
  FROM pg_index x JOIN pg_class i ON i.oid = x.indexrelid JOIN pg_class t ON t.oid = x.indrelid
  WHERE t.relnamespace = 'work'::regnamespace
  AND NOT EXISTS (SELECT 1 FROM pg_constraint c WHERE c.conindid = x.indexrelid)"""
_PG_DELETE = {
    "a": "NO ACTION",
    "r": "RESTRICT",
    "c": "CASCADE",
    "n": "SET NULL",
    "d": "SET DEFAULT",
}


def _pg_class(data_type, precision, scale):
    if data_type in ("bigint", "integer", "smallint"):
        return "integer"
    if data_type == "numeric":
        return f"numeric({precision},{scale})" if precision else "numeric"
    return {
        "text": "text",
        "character varying": "text",
        "double precision": "real",
        "real": "real",
        "bytea": "blob",
        "timestamp with time zone": "timestamp",
    }.get(data_type, data_type)


def _pg_list(db, sql):
    return db.observe(sql)[0][0] or []


def infer_postgres(db) -> dict:
    """Declared schema of the `work` schema of a PostgreSQL database, in the infer() shape."""
    tables = {}
    for table, name, data_type, nullable, default, identity, precision, scale in _pg_list(
        db, _PG_COLUMNS
    ):
        spec = tables.setdefault(
            table,
            {
                "columns": [],
                "primary_key": [],
                "generated_key": False,
                "autoincrement": False,
                "unique": [],
                "indexes": [],
                "foreign_keys": [],
                "checks": [],
            },
        )
        spec["columns"].append(
            {
                "name": name,
                "type": data_type,
                "class": _pg_class(data_type, precision, scale),
                "not_null": nullable == "NO",
                "default": default,
                "pk": 0,
            }
        )
        if identity == "YES":
            spec["generated_key"] = spec["autoincrement"] = True
    for table, kind, cols, target, refs, deletion, definition in _pg_list(db, _PG_CONSTRAINTS):
        spec = tables[table]
        if kind == "p":
            spec["primary_key"] = cols
        elif kind == "u":
            spec["unique"].append(cols)
        elif kind == "f":
            spec["foreign_keys"].append(
                {
                    "columns": cols,
                    "table": target,
                    "references": refs,
                    "on_delete": _PG_DELETE[deletion],
                    "on_update": None,
                }
            )
        elif kind == "c":
            spec["checks"].append(definition)
    for table, name, unique, cols in _pg_list(db, _PG_INDEXES):
        tables[table]["indexes"].append({"name": name, "columns": cols, "unique": unique})
    for spec in tables.values():
        spec["unique"].sort()
        if not (spec["generated_key"] and len(spec["primary_key"]) == 1):
            spec["generated_key"] = False
    return {"version": SCHEMA_VERSION, "tables": tables, "inferred": {}, "observed": {}}


def _pg_install(schema, db, rows):
    kinds = schema.get("inferred", {}).get("kinds", {})
    for statement in ddl(schema, "postgres"):
        db.execute(statement)
    sequences = {}
    if rows:
        for table in order(schema):
            for row in rows.get("tables", {}).get(table, []):
                names = list(row)
                db.execute(
                    f"INSERT INTO {_q(table)} ({', '.join(map(_q, names))})"
                    f" OVERRIDING SYSTEM VALUE VALUES ({', '.join('?' * len(names))})",
                    [
                        bytes.fromhex(row[n])
                        if schema["tables"][table]["columns"][i]["class"] == "blob"
                        and isinstance(row[n], str)
                        else row[n]
                        for i, n in enumerate(names)
                    ],
                )
    for table, spec in schema["tables"].items():
        if spec["generated_key"]:
            key = spec["primary_key"][0]
            seq = rows.get("sequences", {}).get(table, 0) if rows else 0
            top = max(
                seq or 0,
                max((r[key] for r in (rows or {}).get("tables", {}).get(table, [])), default=0),
            )
            db.execute(
                f"SELECT setval(pg_get_serial_sequence('{table}', '{key}'), ?, ?)",
                [max(top, 1), top > 0],
            )
            sequences[table] = top
    db.commit()
    found = infer_postgres(db)
    projection = None
    if rows:
        projection = {"tables": {}, "sequences": sequences}
        for table in order(schema):
            spec = schema["tables"][table]
            parts = []
            for c in spec["columns"]:
                name = c["name"]
                if kinds.get(f"{table}.{name}") == "timestamp_utc":
                    parts.append(
                        f"to_char({_q(name)} AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"')"
                    )
                elif c["class"] == "blob":
                    parts.append(f"encode({_q(name)}, 'hex')")
                elif c["class"].startswith("numeric"):
                    parts.append(f"{_q(name)}::double precision")
                else:
                    parts.append(_q(name))
            keys = spec["primary_key"] or [c["name"] for c in spec["columns"]]
            data = _pg_list(
                db,
                f"SELECT json_agg(json_build_array({', '.join(parts)})"
                f" ORDER BY {', '.join(map(_q, keys))}) FROM {_q(table)}",
            )
            names = [c["name"] for c in spec["columns"]]
            projection["tables"][table] = [dict(zip(names, r, strict=True)) for r in data]
    return found, sequences, projection


def install(schema, dialect, target, *, rows=None) -> dict:
    """Install the delivered schema on blank storage, optionally load rows, verify round trip.

    `target` is a SQLite path for "sqlite" and an open `transfer_postgres` database for
    "postgres" (or None to start a disposable PostgreSQL 17 server).
    """
    if dialect == "sqlite":
        found, sequences, projection = _sqlite_install(schema, target, rows)
    elif dialect == "postgres":
        if target is None:
            from .transfer_postgres import server

            with server() as pg:
                db = pg.database()
                try:
                    return install(schema, dialect, db, rows=rows)
                finally:
                    db.close()
        if _pg_list(
            target,
            "SELECT json_agg(relname) FROM pg_class WHERE relnamespace = 'work'::regnamespace",
        ):
            raise DataError("target_not_blank")
        found, sequences, projection = _pg_install(schema, target, rows)
    else:
        raise DataError("unsupported_dialect")
    differences = _differences(shape(schema, dialect=dialect), shape(found, dialect=dialect))
    data = []
    if rows is not None:
        for table in order(schema):
            for index, (a, b) in enumerate(
                zip(rows["tables"].get(table, []), projection["tables"].get(table, []))
            ):
                found_diff = pj.first_difference(a, b)
                if found_diff:
                    data.append(
                        {
                            "table": table,
                            "row": index,
                            "path": found_diff[0],
                            "kind": found_diff[1],
                            "expected": a.get(found_diff[0]),
                            "actual": b.get(found_diff[0]),
                        }
                    )
            if len(rows["tables"].get(table, [])) != len(projection["tables"].get(table, [])):
                data.append({"table": table, "row": None, "path": "count", "kind": "shape"})
    return {
        "dialect": dialect,
        "schema_digest": digest(shape(schema, dialect=dialect)),
        "matches": not differences and not data,
        "differences": differences,
        "data_differences": data,
        "sequences": sequences,
    }


# ---- Delivered importer --------------------------------------------------------------------

_MIGRATOR = r'''#!/usr/bin/env python3
"""Delivered importer. Copies a consistent snapshot of the source SQLite database into the
delivered schema on blank storage. Standard library only.

usage: python import_data.py --source SRC.db --target DST.db [--dry-run] [--reset-sessions]
"""

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

SPEC = json.loads(r"""__SPEC__""")


def fail(code, **detail):
    print(json.dumps({"ok": False, "error": code, **detail}, sort_keys=True))
    return 3


def q(name):
    return '"' + name.replace('"', '""') + '"'


def main(argv=None):
    parser = argparse.ArgumentParser(description="Import data into the delivered schema.")
    parser.add_argument("--source", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--reset-sessions", action="store_true")
    args = parser.parse_args(argv)
    source, target = Path(args.source), Path(args.target)
    if not source.is_file():
        return fail("source_missing")
    if target.exists() and target.stat().st_size:
        return fail("target_not_blank")
    snap = sqlite3.connect(":memory:")
    origin = sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)
    origin.backup(snap)  # One consistent snapshot, even while the source app is running.
    origin.close()
    present = {
        name: [row[1] for row in snap.execute(f"PRAGMA table_info({q(name)})")]
        for (name,) in snap.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    counts, skipped = {}, []
    for table in SPEC["order"]:
        cols = present.get(table)
        if cols is None:
            if SPEC["required"].get(table):
                return fail("mapping_missing", table=table)
            skipped.append(table)
            continue
        missing = [c for c in SPEC["required"].get(table, []) if c not in cols]
        missing += [c for c in SPEC["credentials"].get(table, []) if c not in cols]
        if missing:
            return fail("incompatible_credentials" if set(missing) & set(
                SPEC["credentials"].get(table, [])) else "mapping_missing",
                table=table, columns=missing)
        counts[table] = snap.execute(f"SELECT COUNT(*) FROM {q(table)}").fetchone()[0]
        if table in SPEC["sessions"] and counts[table]:
            if not args.reset_sessions:
                return fail("incompatible_credentials", table=table, active=counts[table],
                            hint="sessions cannot move between runtimes; pass --reset-sessions")
            skipped.append(table)
    if args.dry_run:
        print(json.dumps({"ok": True, "dry_run": True, "counts": counts, "skipped": skipped},
                         sort_keys=True))
        return 0
    partial = target.with_name(target.name + ".partial")
    partial.unlink(missing_ok=True)
    dst = sqlite3.connect(partial, isolation_level=None)
    dst.executescript(";\n".join(SPEC["ddl"]) + ";")
    dst.execute("BEGIN")
    imported, sequences = {}, {}
    for table in SPEC["order"]:
        if table in skipped or table in SPEC["fault_drop"]:
            imported[table] = 0
            continue
        cols = [c for c in SPEC["columns"][table] if c in present[table]]
        rows = snap.execute(f"SELECT {', '.join(map(q, cols))} FROM {q(table)}").fetchall()
        dst.executemany(
            f"INSERT INTO {q(table)} ({', '.join(map(q, cols))})"
            f" VALUES ({', '.join('?' * len(cols))})",
            rows,
        )
        imported[table] = len(rows)
    has_seq = snap.execute(
        "SELECT 1 FROM sqlite_master WHERE name = 'sqlite_sequence'").fetchone()
    for table, key in SPEC["autoincrement"].items():
        seq = snap.execute("SELECT seq FROM sqlite_sequence WHERE name = ?",
                           (table,)).fetchone() if has_seq and table in present else None
        top = dst.execute(f"SELECT MAX({q(key)}) FROM {q(table)}").fetchone()[0] or 0
        value = 0 if SPEC["fault_sequence"] else max(top, seq[0] if seq else 0)
        dst.execute("DELETE FROM sqlite_sequence WHERE name = ?", (table,))
        if value:
            dst.execute("INSERT INTO sqlite_sequence(name, seq) VALUES (?, ?)", (table, value))
        sequences[table] = value
    for statement in SPEC.get("programs", []):
        dst.execute(statement)  # After the rows: an import never fires a trigger.
    problems = dst.execute("PRAGMA foreign_key_check").fetchall()
    integrity = dst.execute("PRAGMA integrity_check").fetchone()[0]
    if problems or integrity != "ok":
        dst.execute("ROLLBACK")
        dst.close()
        partial.unlink(missing_ok=True)
        return fail("integrity_failed", foreign_keys=len(problems), integrity=integrity)
    dst.execute("COMMIT")
    dst.close()
    os.replace(partial, target)
    print(json.dumps({"ok": True, "imported": imported, "sequences": sequences,
                      "reset_sessions": args.reset_sessions, "skipped": skipped},
                     sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
'''


def migrator_source(schema, *, fault="") -> str:
    """Text of the standalone delivered importer for `schema`.

    `fault` builds a deliberately broken control: "drop:<table>" skips a table and
    "reset_sequence" loses the key history. Delivered importers never carry a fault.
    """
    if fault and not re.fullmatch(r"drop:\w+|reset_sequence", fault):
        raise DataError("invalid_fault")
    inferred = schema.get("inferred", {})
    credentials = {}
    for where, kind in inferred.get("kinds", {}).items():
        if kind == "credential_hash":
            table, column = where.split(".", 1)
            credentials.setdefault(table, []).append(column)
    spec = {
        "order": order(schema),
        "ddl": ddl(schema, "sqlite"),
        "columns": {t: [c["name"] for c in s["columns"]] for t, s in schema["tables"].items()},
        "required": {
            t: [
                c["name"]
                for c in s["columns"]
                if c["not_null"]
                and c["default"] is None
                and not (s["generated_key"] and s["primary_key"] == [c["name"]])
            ]
            for t, s in schema["tables"].items()
        },
        "credentials": credentials,
        "sessions": inferred.get("session_tables", []),
        "autoincrement": {
            t: s["primary_key"][0] for t, s in schema["tables"].items() if s["autoincrement"]
        },
        "fault_drop": [fault[5:]] if fault.startswith("drop:") else [],
        "fault_sequence": fault == "reset_sequence",
        **({"programs": schema["programs"]} if schema.get("programs") else {}),
    }
    text = json.dumps(spec, ensure_ascii=True, sort_keys=True, indent=1)
    return _MIGRATOR.replace("__SPEC__", text)


def run_migrator(script, source, target, *, dry_run=False, reset_sessions=False) -> dict:
    command = [sys.executable, "-I", str(script), "--source", str(source), "--target", str(target)]
    command += ["--dry-run"] * dry_run + ["--reset-sessions"] * reset_sessions
    done = subprocess.run(command, check=False, capture_output=True, text=True, timeout=120)
    try:
        result = json.loads(done.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        result = {"ok": False, "error": "migrator_crashed", "detail": pj.sanitize(done.stderr)}
    return {**result, "exit": done.returncode}


# ---- States, invariants and classification ------------------------------------------------


def observe(db_path) -> dict:
    """Independent state after one step: the application reader and the generic projection."""
    try:
        reader = pj.read_committed(db_path)
    except pj.ReaderError as error:
        reader = {"error": str(error)}
    try:
        projection = project(db_path)
    except DataError as error:
        projection = {"error": str(error)}
    return {"reader": reader, "projection": projection}


def observe_tables(db_path) -> dict:
    """State of an application without a dedicated reader: every table, nothing inferred."""
    try:
        return {"reader": {}, "projection": project(db_path)}
    except (DataError, sqlite3.Error) as error:
        return {"reader": {}, "projection": {"error": type(error).__name__}}


def read_tables(db_path) -> dict:
    try:
        return project(db_path)
    except (DataError, OSError, sqlite3.Error) as error:
        raise pj.ReaderError("projection_failed") from error


def _normal(value, since):
    if isinstance(value, dict):
        return {k: _normal(v, since) for k, v in value.items()}
    if isinstance(value, list):
        return [_normal(v, since) for v in value]
    if isinstance(value, str):
        if _UTC.match(value) and value >= since:
            return "<now>"
        return _RANDOM.sub("<random>", value)
    return value


def normalize_state(state, since) -> dict:
    """Replace values created during the run (UTC timestamps, random tokens), sort rows."""
    out = _normal(state, since)
    tables = out.get("projection", {}).get("tables")
    if isinstance(tables, dict):
        for name, rows in tables.items():
            tables[name] = sorted(rows, key=pj.canonical)
    return out


def invariants(run, actors) -> list:
    """Ownership and integrity invariants that hold whatever the other sides do."""
    out = []
    previous = None
    for item in run.get("states", []):
        state, after = item["state"], item["after"]
        reader = state.get("reader", {})
        for key in ("orphan_links", "foreign_links"):
            if reader.get(key):
                out.append({"after": after, "invariant": key, "count": reader[key]})
        tables = state.get("projection", {}).get("tables")
        if previous is not None and isinstance(tables, dict) and after in actors:
            users = {r.get("id"): r.get("username") for r in tables.get("users", [])}
            for table, column in _owner_columns(previous, tables).items():
                before = {pj.canonical(r): r for r in previous.get(table, [])}
                now = {pj.canonical(r): r for r in tables.get(table, [])}
                for changed in [*(set(before) - set(now)), *(set(now) - set(before))]:
                    row = before.get(changed) or now[changed]
                    if users.get(row.get(column)) not in (actors[after], None):
                        out.append(
                            {
                                "after": after,
                                "invariant": "foreign_write",
                                "table": table,
                                "owner": users.get(row.get(column)),
                                "actor": actors[after],
                            }
                        )
                        break
        previous = tables if isinstance(tables, dict) else previous
    return out


def _owner_columns(*states):
    out = {}
    for tables in states:
        for table, rows in tables.items():
            for column in _OWNER_NAMES:
                if rows and column in rows[0]:
                    out.setdefault(table, column)
    return out


def _state_difference(a, b, since):
    sa, sb = a.get("states", []), b.get("states", [])
    for index in range(max(len(sa), len(sb))):
        if index >= len(sa) or index >= len(sb) or sa[index]["after"] != sb[index]["after"]:
            return {
                "after": (sa[index] if index < len(sa) else sb[index])["after"],
                "path": "states",
                "kind": "missing",
                "index": index,
            }
        left, right = (normalize_state(s[index]["state"], since) for s in (sa, sb))
        found = pj.first_difference(left, right)
        if found:
            return {
                "after": sa[index]["after"],
                "path": found[0],
                "kind": found[1],
                "index": index,
                "expected": pj.pluck(left, found[0]),
                "actual": pj.pluck(right, found[0]),
            }
    return None


def _schema_errors(run):
    return sorted(e for e in run.get("log_errors", []) if SCHEMA_ERROR.search(e))


def compare_sides(journey, rules_doc, left, right, since) -> dict | None:
    """First difference between two runs: responses, reader steps and the state after each step."""
    if left.get("status") != "ok" or right.get("status") != "ok":
        if left.get("status") == right.get("status") and left.get("error") == right.get("error"):
            return None
        return {
            "via": "execution",
            "step": None,
            "rule": None,
            "path": "status",
            "kind": "error",
            "error": right.get("error") or left.get("error"),
        }
    response = pj.compare_journey(journey, rules_doc, left, right)
    state = _state_difference(left, right, since)
    steps = ["start", *(s["id"] for s in journey["steps"])]
    rules = {s["id"]: s["rule"] for s in journey["steps"]}
    first = None
    if response["status"] == "different":
        d = response["detail"]
        first = {
            "via": "reader" if "reader" in d["path"] else "response",
            "step": d["step"],
            "rule": d["rule"],
            "path": d["path"],
            "kind": d["kind"],
        }
    if state and (first is None or steps.index(state["after"]) < steps.index(first["step"])):
        first = {
            "via": "state",
            "step": state["after"],
            "rule": rules.get(state["after"]),
            "path": state["path"],
            "kind": state["kind"],
            "expected": state.get("expected"),
            "actual": state.get("actual"),
            "response_identical": response["status"] == "matched"
            or response["detail"]["step"] != state["after"],
        }
    return first


def diagnose(journey, rules_doc, runs, since, *, repeat=None) -> dict:
    """Classify one journey from runs R1, R2, T and M (and an optional repeated T and M pair).

    Codes: infrastructure, incomplete, reference_divergent, invariant, target_only,
    migrated_only, shared_schema, shared and matched. Each carries its repair route.
    """

    def result(code, **detail):
        return {"code": code, "route": ROUTES[code], **detail}

    for side in ("R1", "R2"):
        if runs[side].get("status") != "ok":
            return result("infrastructure", side=side, error=runs[side].get("error"))
    if any(run.get("reader_missing") for run in runs.values()):
        return result("incomplete", reason="reader_missing")
    divergent = compare_sides(journey, rules_doc, runs["R1"], runs["R2"], since)
    if divergent:
        return result("reference_divergent", difference=divergent)
    actors = {s["id"]: s["actor"] for s in journey["steps"]}
    broken = {side: invariants(run, actors) for side, run in runs.items()}
    broken = {side: found for side, found in broken.items() if found}
    t = compare_sides(journey, rules_doc, runs["R1"], runs["T"], since)
    m = compare_sides(journey, rules_doc, runs["R1"], runs["M"], since)
    detail = {"T": t, "M": m, "invariants": broken}
    if broken.get("R1") or broken.get("R2"):
        return result("invariant", sides=sorted(broken), **detail)
    if t and m:
        shared = set(_schema_errors(runs["T"])) & set(_schema_errors(runs["M"]))
        if shared and repeat is not None:
            again = set(_schema_errors(repeat.get("T", {}))) & set(
                _schema_errors(repeat.get("M", {}))
            )
            shared &= again
        if shared and repeat is not None:
            return result("shared_schema", errors=sorted(shared), reproducible=True, **detail)
        return result("shared", errors=sorted(shared), **detail)
    if t:
        return result("target_only", errors=_schema_errors(runs["T"]), **detail)
    if m:
        return result("migrated_only", **detail)
    if broken:
        return result("invariant", sides=sorted(broken), **detail)
    return result("matched", invariants={})


# ---- Four-way execution ---------------------------------------------------------------------


def _plan(journey):
    restart = {"id": "zz_restart", "actor": "process", "op": "restart", "rule": None}
    reader = {"id": "zz_reader", "actor": "reader", "op": "reader", "rule": None}
    return {**journey, "steps": [*journey["steps"], restart, reader]}


def _snapshot(impl, seed, workdir, server_factory) -> Path:
    """Start a reference on its own factory, copy a consistent pre-action snapshot, stop it."""
    workdir.mkdir(parents=True)
    db = workdir / "data.sqlite"
    server = server_factory(impl, db, seed, workdir)
    server.start()
    try:
        if hasattr(server, "sync"):
            server.sync()
        out = workdir / "snapshot.sqlite"
        source = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)
        target = sqlite3.connect(out)
        try:
            source.backup(target)
        finally:
            source.close()
            target.close()
        return out
    finally:
        server.stop()


def _probe(impl, seed, workdir, server_factory) -> tuple:
    """The candidate's own schema, installed by its factory on blank storage."""
    workdir.mkdir(parents=True)
    db = workdir / "data.sqlite"
    server = server_factory(impl, db, seed, workdir)
    error = None
    try:
        server.start()
    except pj.RunError as failure:
        error = str(failure)
    finally:
        server.stop()
    return infer(db), error


def four_way(
    reference_dir,
    candidate_dir,
    evidence_dir,
    *,
    journeys=None,
    fault="",
    migrator=None,
    seed=pj.DEFAULT_SEED,
    browser=None,
    workers=4,
    server_factory=pj.AppServer,
    rules=None,
    reader=pj.read_committed,
    observer=None,
) -> dict:
    """Run R1, R2, T and M for the selected journeys and classify every journey.

    `fault` seeds a candidate data fault (BISIM_DATA_FAULT). `migrator(schema) -> str` builds
    the importer text; the default is the delivered `migrator_source`.
    """
    rules = rules or pj.FrozenRules()
    doc, journey_map = rules.doc, rules.journeys
    selected = list(journeys) if journeys else list(journey_map)
    if any(j not in journey_map for j in selected):
        raise pj.RunError("unknown_journey")
    reference = pj.load_implementation(reference_dir)
    candidate = pj.load_implementation(candidate_dir, data_fault=fault)
    evidence = Path(evidence_dir)
    evidence.mkdir(parents=True, exist_ok=True)
    since = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    work = Path(tempfile.mkdtemp(prefix="bisim-data-"))
    owned = browser is None
    browser = browser or pj.BrowserClient()
    started = time.monotonic()
    report = {"rules_digest": rules.digest, "fault": fault or None, "journeys": {}}
    try:
        try:
            snapshot = _snapshot(reference, seed, work / "source", server_factory)
        except (pj.RunError, OSError, sqlite3.Error) as error:
            code = {
                "code": "infrastructure",
                "route": "blocked",
                "side": "R3",
                "error": pj.sanitize(error, 80),
            }
            report["journeys"] = {j: code for j in selected}
            return _finish(report, evidence, started)
        schema, probe_error = _probe(candidate, seed, work / "probe", server_factory)
        report["schema"] = {
            "digest": digest(shape(schema)),
            "probe_error": probe_error,
            "install": install(schema, "sqlite", work / "install.sqlite"),
            "inferred": schema["inferred"],
        }
        (evidence / "schema.json").write_text(json.dumps(schema, indent=1, sort_keys=True))
        script = evidence / "import_data.py"
        script.write_text((migrator or migrator_source)(schema), encoding="utf8")
        migrated = work / "migrated.sqlite"
        dry = run_migrator(script, snapshot, migrated, dry_run=True)
        dry["wrote"] = migrated.exists()
        real = run_migrator(script, snapshot, migrated)
        report["migration"] = {"dry_run": dry, "result": real}

        def prepare(db):
            if not real.get("ok"):
                raise pj.RunError("migration_failed")
            shutil.copyfile(migrated, db)

        runner = pj.Runner(
            browser,
            seed,
            reader,
            work / "runs",
            server_factory=server_factory,
            observe=observer or observe,
        )
        sides = {
            "R1": (reference, None),
            "R2": (reference, None),
            "T": (candidate, None),
            "M": (candidate, prepare),
        }
        with ThreadPoolExecutor(workers) as pool:
            jobs = {
                (j, side): pool.submit(runner.run, impl, _plan(journey_map[j]), None, hook)
                for j in selected
                for side, (impl, hook) in sides.items()
            }
            runs = {key: job.result() for key, job in jobs.items()}
            for j in selected:
                plan = _plan(journey_map[j])
                four = {side: runs[(j, side)] for side in sides}
                verdict = diagnose(plan, doc, four, since)
                if verdict["code"] == "shared" and verdict["errors"]:
                    repeat = {
                        side: pool.submit(runner.run, candidate, plan, None, hook)
                        for side, (_, hook) in sides.items()
                        if side in ("T", "M")
                    }
                    repeat = {side: job.result() for side, job in repeat.items()}
                    verdict = diagnose(plan, doc, four, since, repeat=repeat)
                report["journeys"][j] = verdict
        runs_doc = {f"{j}/{side}": run for (j, side), run in runs.items()}
        (evidence / "runs.json").write_text(json.dumps(runs_doc, sort_keys=True, default=str))
        runner.close()
        return _finish(report, evidence, started)
    finally:
        shutil.rmtree(work, ignore_errors=True)
        if owned:
            browser.close()


def _finish(report, evidence, started):
    codes = sorted({v["code"] for v in report["journeys"].values()})
    report["codes"] = codes
    report["blocked"] = any(ROUTES[c] == "blocked" for c in codes)
    report["ok"] = codes == ["matched"]
    report["seconds"] = round(time.monotonic() - started, 1)
    (evidence / "four_way.json").write_text(
        json.dumps(report, indent=1, sort_keys=True, default=str), encoding="utf8"
    )
    return report


# ---- Recovery -----------------------------------------------------------------------------


def _call(base, method, path, body=None, cookie="", key=""):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(base + path, data=data, method=method)
    request.add_header("Content-Type", "application/json")
    if cookie:
        request.add_header("Cookie", cookie)
    if key:
        request.add_header("Idempotency-Key", key)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            status, headers, raw = response.status, response.headers, response.read()
    except urllib.error.HTTPError as error:
        status, headers, raw = error.code, error.headers, error.read()
    cookie_header = (headers.get("Set-Cookie") or "").split(";")[0]
    return status, (json.loads(raw) if raw.strip() else None), cookie_header


def _backup(db, out):
    source = sqlite3.connect(Path(db).resolve().as_uri() + "?mode=ro", uri=True, timeout=10)
    target = sqlite3.connect(out)
    try:
        source.backup(target)
    finally:
        source.close()
        target.close()


def _restore(backup, db, attempts=20):
    for attempt in range(attempts):
        try:
            source, target = sqlite3.connect(backup), sqlite3.connect(db, timeout=5)
            try:
                source.backup(target)
                return
            finally:
                source.close()
                target.close()
        except sqlite3.OperationalError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.1)


def _effect_visible(edit, reader):
    rows = [b for rows in reader["bookmarks"].values() for b in rows]
    mine = reader["bookmarks"].get(edit["actor"], [])
    if edit["kind"] == "create":
        body = edit["body"]
        return any(b["title"] == body["title"] and b["url"] == body["url"] for b in mine)
    if edit["kind"] == "update":
        return any(b["id"] == edit["id"] and b["title"] == edit["body"]["title"] for b in rows)
    return any(b["id"] == edit["id"] and b["archived"] == 1 for b in rows)


def recovery(
    candidate_dir, workdir, *, lossy=False, seed=pj.DEFAULT_SEED, server_factory=pj.AppServer
) -> dict:
    """Back up mid-run, accept more edits, lose the live file, restore and replay the journal.

    Every accepted edit must be visible in committed data after recovery. `lossy` drops the
    last journal entry during replay to prove that a lossy recovery is caught.
    """
    impl = pj.load_implementation(candidate_dir)
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    db = workdir / "data.sqlite"
    server = server_factory(impl, db, seed, workdir)
    edits = [
        {
            "kind": "create",
            "actor": "alice",
            "method": "POST",
            "path": "/api/bookmarks",
            "body": {"title": "Before backup", "url": "https://example.test/r/1", "tags": ["r"]},
            "key": "recovery-1",
        },
        {
            "kind": "create",
            "actor": "alice",
            "method": "POST",
            "path": "/api/bookmarks",
            "body": {"title": "After backup", "url": "https://example.test/r/2"},
            "key": "recovery-2",
        },
        {
            "kind": "update",
            "actor": "alice",
            "method": "PUT",
            "path": "/api/bookmarks/13",
            "body": {"title": "Recovered edit", "url": "https://example.test/r/13"},
            "id": 13,
        },
        {
            "kind": "archive",
            "actor": "alice",
            "method": "POST",
            "path": "/api/bookmarks/22/archive",
            "id": 22,
        },
    ]
    journal, backup_at = [], None
    backup = workdir / "backup.sqlite"
    server.start()
    try:
        _, _, cookie = _call(
            server.base, "POST", "/api/login", {"username": "alice", "password": "alice-pass"}
        )
        for index, edit in enumerate(edits):
            if index == 1:
                _backup(db, backup)
                backup_at = len(journal)
            status, _, _ = _call(
                server.base,
                edit["method"],
                edit["path"],
                edit.get("body"),
                cookie,
                edit.get("key", ""),
            )
            if status in (200, 201):
                journal.append(edit)
        server.stop()
        _restore(backup, db)  # The live file is replaced by the mid-run backup.
        restored = pj.read_committed(db)
        missing = [i for i, edit in enumerate(journal) if not _effect_visible(edit, restored)]
        server.start()
        _, _, cookie = _call(
            server.base, "POST", "/api/login", {"username": "alice", "password": "alice-pass"}
        )
        replay = journal[backup_at:-1] if lossy else journal[backup_at:]
        replayed = []
        for edit in replay:
            status, _body, _ = _call(
                server.base,
                edit["method"],
                edit["path"],
                edit.get("body"),
                cookie,
                edit.get("key", ""),
            )
            replayed.append(status in (200, 201) or (status == 409 and edit["kind"] == "archive"))
    finally:
        server.stop()
    reader = pj.read_committed(db)
    lost = [i for i, edit in enumerate(journal) if not _effect_visible(edit, reader)]
    return {
        "accepted": len(journal),
        "backup_after": backup_at,
        "replayed": sum(replayed),
        "missing_after_restore": missing,
        "lost": lost,
        "ok": bool(journal) and not lost and all(replayed),
    }
