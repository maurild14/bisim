"""Draft a bounded, reviewable transfer from a closed synthetic SQLite snapshot."""

import sqlite3
from collections import defaultdict
from graphlib import TopologicalSorter

from . import data_readers, repo_transfer
from .repo_store import Denied, require

KINDS = {
    "INT": "integer",
    "INTEGER": "integer",
    "BIGINT": "integer",
    "TEXT": "text",
    "VARCHAR": "text",
    "BOOLEAN": "boolean",
    "BOOL": "boolean",
}


def destination(contract):
    name = (
        contract.get("store") or ("postgres" if contract["data"] == "move" else "sqlite")
    ).lower()
    name = {"postgresql": "postgres", "sqlite3": "sqlite"}.get(name, name)
    require(name in ("sqlite", "postgres"), "unsupported_store")
    require(contract["data"] != "move" or name == "postgres", "combined_requires_postgres")
    return name


def _identity(db, name, fields):
    """Only use a declared key. Accidental uniqueness in a small fixture is insufficient."""
    primary = tuple(row[1] for row in sorted(fields, key=lambda row: row[5]) if row[5])
    keys = {primary} if primary else set()
    for _, index, unique, _, partial in db.execute("SELECT * FROM pragma_index_list(?)", (name,)):
        if not unique:
            continue
        require(not partial, "review_identity_required")
        query = 'SELECT name, coll FROM pragma_index_xinfo(?) WHERE "key" ORDER BY seqno'
        parts = db.execute(query, (index,)).fetchall()
        require(
            all(column and collation == "BINARY" for column, collation in parts),
            "review_identity_required",
        )
        keys.add(tuple(column for column, _ in parts))
    require(len(keys) == 1, "review_identity_required")
    key = keys.pop()
    require(len(key) == 2, "review_identity_required")
    return key


def _target(field):
    # The destination reserves id for a new physical identity.
    return "source_id" if field == "id" else field


def _table(db, name):
    repo_transfer._identifier(name)
    fields = db.execute("SELECT * FROM pragma_table_xinfo(?) ORDER BY cid", (name,)).fetchall()
    require(2 <= len(fields) <= 10, "review_columns_required")
    columns, projection = {}, {}
    for _, column, kind, _, _, _, hidden in fields:
        repo_transfer._identifier(column)
        require(not hidden and kind.upper() in KINDS, "review_columns_required")
        target = _target(column)
        require(target not in columns, "review_columns_required")
        columns[target] = KINDS[kind.upper()]
        projection[target] = column
    return {
        "source": name,
        "target": name,
        "key": [_target(column) for column in _identity(db, name, fields)],
        "columns": columns,
        "projection": projection,
        "mapping": projection.copy(),
        "references": {},
    }


def _relationships(db, table, tables):
    groups = defaultdict(list)
    query = "SELECT * FROM pragma_foreign_key_list(?) ORDER BY id, seq"
    for row in db.execute(query, (table["source"],)):
        groups[row[0]].append(row)
    for group in groups.values():
        parent = group[0][2]
        fields = [_target(row[3]) for row in group]
        referenced = [_target(row[4]) for row in group]
        require(
            len(group) == 2
            and parent in tables
            and fields[0] == table["key"][0]
            and fields[1] not in table["references"]
            and referenced == tables[parent]["key"]
            and all(row[5:7] == ("NO ACTION", "NO ACTION") for row in group),
            "review_relationship_required",
        )
        table["references"][fields[1]] = parent


def _edits(tables, groups):
    edits = []
    for table, rows in zip(tables, groups, strict=True):
        for field, kind in table["columns"].items():
            if field in table["key"] or field in table["references"]:
                continue
            for row in repo_transfer._project(table, rows[:2], "projection"):
                if kind == "boolean":
                    value = not row[field]
                elif kind == "integer":
                    value = int(row[field] == 0)
                else:
                    value = "bisim-check" if row[field] != "bisim-check" else "bisim-control"
                edits.append(
                    {
                        "table": table["target"],
                        "column": field,
                        "key": repo_transfer._key(table, row),
                        "value": value,
                    }
                )
            break
    require(edits, "review_edits_required")
    return edits


def suggest(source, target):
    """Inspect metadata and bounded rows under a single read-only transaction."""
    try:
        with data_readers.open_reader("sqlite", str(source)) as snapshot:
            db = snapshot._db
            require(1 <= len(snapshot._tables) <= 4, "review_tables_required")
            tables = {name: _table(db, name) for name in sorted(snapshot._tables)}
            for table in tables.values():
                _relationships(db, table, tables)
            order = TopologicalSorter(
                {key: table["references"].values() for key, table in tables.items()}
            ).static_order()
            ordered = [tables[key] for key in order]
            groups = repo_transfer._read(snapshot, ordered)
            plan = {
                "schema": "offline-transfer/v1",
                "target": target,
                "tables": ordered,
                "chunk": 8,
                "interrupt": "after",
                "budget_ms": 120000,
                "recovery": "reverse",
                "edits": _edits(ordered, groups),
            }
            repo_transfer._validate(plan)
            return plan
    except Denied:
        raise
    except (sqlite3.Error, data_readers.ReaderError, TypeError, KeyError, ValueError, OSError):
        raise Denied("review_mapping_required") from None
