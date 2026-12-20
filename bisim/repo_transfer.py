"""Offline, operator-reviewed synthetic data rehearsal. No application code or project SQL."""

import hashlib
import json
import re
import sqlite3
import time
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from . import data_compare, data_readers, transfer_postgres
from .rehearsal import canonical, fingerprint
from .transfer_offline import _SQLite

_TYPES = {"integer": "BIGINT", "boolean": "BOOLEAN", "text": "TEXT"}


class _Gap(ValueError):
    pass


def _check(condition, reason="invalid_transfer"):
    if not condition:
        raise _Gap(reason)


def _identifier(name):
    _check(isinstance(name, str) and re.fullmatch("[a-z][a-z0-9_]{0,29}", name))
    _check(not name.startswith(("sqlite_", "pg_")))
    return f'"{name}"'


def _scalar(value, kind, *, stored=False):
    if kind == "boolean":
        if stored and type(value) is int and value in (0, 1):
            return bool(value)
        _check(type(value) is bool, "unsupported_conversion")
    elif kind == "integer":
        _check(type(value) is int and abs(value) < 2**53, "unsupported_conversion")
    else:
        # Values cross the bounded psql protocol only as single-line literals.
        _check(
            type(value) is str
            and len(value.encode()) <= 512
            and "\\" not in value
            and all(ord(c) >= 32 for c in value),
            "unsupported_conversion",
        )
    return value


def _validate(plan):
    canonical(plan)
    _check(
        set(plan)
        == {"schema", "target", "tables", "chunk", "interrupt", "recovery", "edits", "budget_ms"}
    )
    _check(plan["schema"] == "offline-transfer/v1" and plan["target"] in ("sqlite", "postgres"))
    _check(plan["interrupt"] in ("before", "after", "none"))
    _check(plan["recovery"] in ("forward", "reverse", "gap"))
    _check(type(plan["chunk"]) is int and 1 <= plan["chunk"] <= 32)
    _check(type(plan["budget_ms"]) is int and 1 <= plan["budget_ms"] <= 300_000)
    _check(type(plan["tables"]) is list and 1 <= len(plan["tables"]) <= 4)
    _check(type(plan["edits"]) is list and 1 <= len(plan["edits"]) <= 16)
    targets = {}
    for table in plan["tables"]:
        _check(
            set(table)
            == {"source", "target", "columns", "projection", "mapping", "key", "references"}
        )
        _identifier(table["source"])
        name = table["target"]
        _identifier(name)
        _check(name not in targets and name not in ("progress", "ledger"))
        columns = table["columns"]
        _check(type(columns) is dict and 2 <= len(columns) <= 10 and "id" not in columns)
        key = table["key"]
        _check(
            type(key) is list
            and len(key) == 2
            and len(set(key)) == 2
            and set(key) <= columns.keys()
        )
        for field, kind in columns.items():
            _identifier(field)
            _check(kind in _TYPES and (field not in key or kind != "boolean"))
        for binding in ("mapping", "projection"):
            fields = table[binding]
            _check(type(fields) is dict and fields.keys() == columns.keys())
            for field in fields.values():
                _identifier(field)
        _check(len(set(table["projection"].values())) == len(columns))
        _check(type(table["references"]) is dict)
        for child, parent in table["references"].items():
            _check(parent in targets and child in columns and child != key[0])
            other = targets[parent]
            _check([columns[key[0]], columns[child]] == [other["columns"][k] for k in other["key"]])
        targets[name] = table
    for edit in plan["edits"]:
        _check(set(edit) == {"table", "key", "column", "value"} and edit["table"] in targets)
        table = targets[edit["table"]]
        field = edit["column"]
        _check(field in table["columns"] and field not in table["key"])
        _check(type(edit["key"]) is list and len(edit["key"]) == 2)
        for value, key in zip(edit["key"], table["key"], strict=True):
            _scalar(value, table["columns"][key])
        _scalar(edit["value"], table["columns"][field])


def _project(table, rows, binding):
    return [
        {
            k: _scalar(row[table[binding][k]], kind, stored=True)
            for k, kind in table["columns"].items()
        }
        for row in rows
    ]


def _key(table, row):
    return [row[k] for k in table["key"]]


def _read(snapshot, tables):
    catalog = snapshot.inventory()["objects"]
    sources = {table["source"] for table in tables}
    _check(len(sources) == len(tables) and sources == set(snapshot._tables), "unreviewed_object")
    _check(
        all(
            obj["kind"] in ("table", "index")
            and (
                obj["kind"] != "table" or obj["name"] in sources or obj["name"] == "sqlite_sequence"
            )
            for obj in catalog
        ),
        "unreviewed_object",
    )
    result = []
    for table in tables:
        name = table["source"]
        fields = set(table["projection"].values())
        _check(fields == snapshot._tables[name] and set(table["mapping"].values()) <= fields)
        _check(len(snapshot._db.execute(f'PRAGMA table_xinfo("{name}")').fetchall()) == len(fields))
        rows = []
        for raw in snapshot.rows(name, sorted(fields)):
            _check(len(rows) < 48, "row_limit")
            rows.append(raw)
        _check(rows, "empty_history")
        keys = [tuple(_key(table, row)) for row in _project(table, rows, "projection")]
        _check(len(set(keys)) == len(keys), "ambiguous_identity")
        result.append([row for _, row in sorted(zip(keys, rows, strict=True))])
    return result


@contextmanager
def _source(path, plan):
    _validate(plan)
    with data_readers.open_reader("sqlite", str(path)) as snapshot:
        rows = _read(snapshot, plan["tables"])
        _check(
            sum((len(group) + plan["chunk"] - 1) // plan["chunk"] for group in rows) <= 48,
            "chunk_limit",
        )
        proof = {
            "schema": "offline-preview/v1",
            "engine": fingerprint(
                [
                    hashlib.sha256(Path(f).read_bytes()).hexdigest()
                    for f in (
                        __file__,
                        transfer_postgres.__file__,
                        data_compare.__file__,
                        data_readers.__file__,
                        Path(__file__).with_name("transfer_offline.py"),
                    )
                ]
            ),
            "plan": fingerprint(plan),
            "target": plan["target"],
            "image": transfer_postgres.IMAGE
            if plan["target"] == "postgres"
            else sqlite3.sqlite_version,
            "catalog": fingerprint(snapshot.inventory()),
            "tables": len(rows),
            "rows": sum(map(len, rows)),
            "boundary": fingerprint(rows),
        }
        yield snapshot, rows, {**proof, "digest": fingerprint(proof)}


def preview(source, plan):
    """Pin both independent projection and proposed transformation before writing."""
    try:
        with _source(source, plan) as (_, _, proof):
            return proof
    except _Gap:
        raise
    except (data_readers.ReaderError, KeyError, TypeError, ValueError, sqlite3.Error, OSError):
        raise ValueError("invalid_transfer") from None


def _names(names):
    return ",".join(map(_identifier, names))


def recovery_kit(dest, material, result):
    """Export only typed synthetic rows. Never copy SQLite pages or authority."""
    plan, rows, proof = (material[k] for k in ("plan", "rows", "proof"))
    _validate(plan)
    _check(
        fingerprint(rows) == proof["boundary"]
        and fingerprint(plan) == proof["plan"]
        and result["digest"] == proof["digest"]
        and result["verdict"] == "pass",
        "transfer_drift",
    )
    dest.mkdir(mode=0o700)
    seed = dest / "seed.db"
    with seed.open("xb"):
        pass
    with closing(sqlite3.connect(seed)) as db, db:
        for table, group in zip(plan["tables"], rows, strict=True):
            name = _identifier(table["source"])
            projection = table["projection"]
            fields = [
                f"{_identifier(projection[key])} {_TYPES[kind]} NOT NULL"
                for key, kind in table["columns"].items()
            ]
            keys = _names(projection[k] for k in table["key"])
            fields.append(f"PRIMARY KEY ({keys})")
            db.execute(f"CREATE TABLE {name} ({','.join(fields)})")
            columns = [projection[k] for k in table["columns"]]
            placeholders = ",".join("?" for _ in columns)
            db.executemany(
                f"INSERT INTO {name} VALUES ({placeholders})",
                [[row[k] for k in columns] for row in group],
            )
    restored = preview(seed, plan)
    _check(restored["boundary"] == proof["boundary"], "recovery_drift")
    with (dest / "transfer.json").open("x", encoding="utf-8") as stream:
        json.dump(plan, stream, indent=2)
    receipt = {
        "schema": "recovery-kit/v1",
        "original": proof["digest"],
        "boundary": proof["boundary"],
        "plan": proof["plan"],
        "preview": restored["digest"],
        "recovery": result["recovery"],
        "next": "Review the reconstructed synthetic tables and request a fresh transfer preview.",
    }
    with (dest / "receipt.json").open("x", encoding="utf-8") as stream:
        json.dump(receipt, stream, indent=2)
    return receipt


def _ddl(plan):
    identity = (
        "BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY"
        if plan["target"] == "postgres"
        else "INTEGER PRIMARY KEY AUTOINCREMENT"
    )
    statements = [
        "CREATE TABLE progress (ordinal INTEGER PRIMARY KEY, seal TEXT NOT NULL)",
        "CREATE TABLE ledger (ordinal INTEGER PRIMARY KEY, seal TEXT NOT NULL)",
    ]
    known = {}
    for table in plan["tables"]:
        fields = ["id " + identity]
        for name, kind in sorted(table["columns"].items()):
            field = _identifier(name)
            fields.append(f"{field} {_TYPES[kind]} NOT NULL")
            if kind == "boolean" and plan["target"] == "sqlite":
                fields[-1] += f" CHECK ({field} IN (0,1))"
        key = table["key"]
        fields.append(f"UNIQUE ({_names(key)})")
        for child, parent in sorted(table["references"].items()):
            fields.append(
                f"FOREIGN KEY ({_names([key[0], child])}) REFERENCES "
                f"{_identifier(parent)} ({_names(known[parent])})"
            )
        known[table["target"]] = key
        statements.append(f"CREATE TABLE {_identifier(table['target'])} ({','.join(fields)})")
    return statements


def _facts(db, table, source=False):
    names = sorted(table["columns"])
    fields = [table["projection"][k] for k in names] if source else names
    name = table["source" if source else "target"]
    query = f"SELECT {_names(fields)} FROM {_identifier(name)}"
    order = "" if source else " ORDER BY id"
    return [
        {
            k: _scalar(value, table["columns"][k], stored=True)
            for k, value in zip(names, row, strict=True)
        }
        for row in db.observe(query + order)
    ]


def _sequence(db, plan):
    names = [t["target"] for t in plan["tables"]]
    if plan["target"] == "postgres":
        return db.verify(_ddl(plan), names)
    schema = dict(
        db.observe(
            "SELECT name,sql FROM sqlite_schema WHERE type='table' AND name!='sqlite_sequence'"
        )
    )
    _check(sorted(schema.values()) == sorted(_ddl(plan)), "schema_drift")
    _check(
        not db.observe("SELECT 1 FROM sqlite_schema WHERE type!='table' AND sql IS NOT NULL"),
        "schema_drift",
    )
    _check(not db.observe("PRAGMA foreign_key_check"), "schema_drift")
    state = dict(db.observe("SELECT name,seq FROM sqlite_sequence"))
    for name in names:
        _check(state[name] >= db.observe(f'SELECT MAX(id) FROM "{name}"')[0][0], "invalid_sequence")
    return state


def application_schema(plan):
    """The SQL supplied to the author, excluding verifier-owned progress tables."""
    return ";\n".join(_ddl(plan)[2:]) + ";\n"


def _installation(plan, root):
    """Admit only the reviewed CREATE TABLE grammar. Never run a project script.

    Type choices are safe to install and must pass the independent catalog check.
    All identifiers, constraints, statement boundaries and their order are fixed.
    """
    statements = _ddl(plan)
    if root is None:
        return statements
    schema = root / "schema.sql"
    _check(
        plan["target"] == "postgres"
        and schema.is_file()
        and schema.resolve() == schema
        and schema.stat().st_nlink == 1
        and schema.stat().st_size <= 32768,
        "schema_required",
    )
    text = schema.read_text(encoding="utf-8")
    parts = text.split(";")
    _check(len(parts) == len(statements) - 1 and not parts[-1].strip(), "invalid_schema")
    for i, sql in enumerate(parts[:-1], start=2):
        normalized = " ".join(sql.split())
        pattern = re.escape(statements[i])
        pattern = re.sub(r"\b(?:BIGINT|TEXT|BOOLEAN)\b", "(?:BIGINT|TEXT|BOOLEAN)", pattern)
        _check(re.fullmatch(pattern, normalized), "invalid_schema")
        statements[i] = normalized
    return statements


def _load(db, plan, rows, result, *, installation=None):
    for sql in _installation(plan, installation):
        db.execute(sql)
    db.commit()
    if installation is not None:
        _sequence(db, plan)
    tables = plan["tables"]
    chunk = plan["chunk"]
    prefix = [[] for _ in tables]
    seals = []

    def reconcile():
        _check(
            db.observe("SELECT ordinal,seal FROM progress ORDER BY ordinal")
            == list(enumerate(seals)),
            "unverified_prefix",
        )
        for table, expected in zip(tables, prefix, strict=True):
            _check(_facts(db, table) == expected, "unverified_prefix")

    for i, table in enumerate(tables):
        projected = _project(table, rows[i], "mapping")
        fields = sorted(table["columns"])
        sql = f"INSERT INTO {_identifier(table['target'])} ({_names(fields)}) VALUES ({','.join('?' for _ in fields)})"
        for start in range(0, len(projected), chunk):
            batch = projected[start : start + chunk]
            ordinal = len(seals)
            seal = fingerprint([result["generation"], result["digest"], ordinal, i, batch])
            while True:
                for row in batch:
                    db.execute(sql, tuple(row[field] for field in fields))
                db.execute("INSERT INTO progress VALUES (?,?)", (ordinal, seal))
                interrupt = plan["interrupt"] if result["resume_index"] is None else "none"
                if interrupt != "before":
                    db.commit()
                    seals.append(seal)
                    prefix[i].extend(batch)
                if interrupt != "none":
                    db.reconnect()
                    reconcile()
                    result["resume_index"] = len(seals)
                if interrupt != "before":
                    break
    reconcile()
    result["chunks"] = seals
    result["identity_map"] = fingerprint(
        [
            [
                [row[0], _key(t, record)]
                for row, record in zip(
                    db.observe(f"SELECT id FROM {_identifier(t['target'])} ORDER BY id"),
                    group,
                    strict=True,
                )
            ]
            for t, group in zip(tables, prefix, strict=True)
        ]
    )
    _sequence(db, plan)
    db.fence()


def _compare(db, plan, expected, result, *, source=False, side="backfill", step=0):
    def stream(table, group):
        for row in group:
            yield (
                canonical(_key(table, row)),
                tuple(canonical(row[k]) for k in sorted(table["columns"])),
            )

    observed = []
    for i, table in enumerate(plan["tables"]):
        actual = _facts(db, table, source)
        observed.append(sorted(actual, key=lambda row, t=table: _key(t, row)))
        report = data_compare.compare(
            stream(table, expected[i]), stream(table, actual), partitions=2
        )
        if report["verdict"] == "regression":
            _check(side not in ("R1", "R2", "restore"), "unstable_reference")
            result["differences"].append(
                {"side": side, "step": step, "table": i, "examples": report["examples"]}
            )
        _check(report["complete"], "incomplete_observation")
    return fingerprint(observed)


def _clone(stack, root, server, base, plan):
    state = _sequence(base, plan)
    copy = stack.enter_context(closing(server.database(base) if server else _SQLite(root)))
    if not server:
        base.reader.backup(copy.writer)
    _check(state == _sequence(copy, plan), "invalid_sequence")
    for table in plan["tables"]:
        query = f"SELECT * FROM {_identifier(table['target'])} ORDER BY id"
        _check(copy.observe(query) == base.observe(query), "restore_failed")
    return copy


def _apply(db, table, edit, source):
    def field(k):
        return _identifier(table["projection"][k] if source else k)

    name = table["source" if source else "target"]
    conditions = " AND ".join(field(k) + "=?" for k in table["key"])
    sql = f"UPDATE {_identifier(name)} SET {field(edit['column'])}=? WHERE {conditions}"
    _check(db.execute(sql, (edit["value"], *edit["key"])).rowcount == 1, "missing_edit")


def _source_clone(stack, root, restore):
    copy = stack.enter_context(closing(_SQLite(root)))
    restore.reader.backup(copy.writer)
    copy.writer.execute("PRAGMA trusted_schema=OFF")
    copy.reader.execute("PRAGMA trusted_schema=OFF")
    return copy


def _control(stack, root, server, plan, expected, *, installation=None):
    # Populate T only from the reviewer projection. Neither the proposed
    # mapping, imported generation nor checkpoint stream participates.
    db = stack.enter_context(closing(server.database() if server else _SQLite(root)))
    for statement in _installation(plan, installation):
        db.execute(statement)
    if installation is not None:
        db.commit()
        _sequence(db, plan)
    for table, rows in zip(plan["tables"], expected, strict=True):
        fields = sorted(table["columns"])
        sql = f"INSERT INTO {_identifier(table['target'])} ({_names(fields)}) VALUES ({','.join('?' for _ in fields)})"
        for row in rows:
            db.execute(sql, tuple(row[name] for name in fields))
    db.commit()
    _sequence(db, plan)
    return db


def _recover(stack, root, server, base, restore, plan, expected, result):
    method = plan["recovery"]
    live = _clone(stack, root, server, base, plan)
    trials = {
        "R1": _source_clone(stack, root, restore),
        "R2": _source_clone(stack, root, restore),
        "T": _control(stack, root, server, plan, expected),
        "M": live,
    }
    checks = result["checks"]
    initial = {"step": 0}
    for side, db in trials.items():
        initial[side] = _compare(db, plan, expected, result, side=side, source=side.startswith("R"))
    checks.append(initial)
    if result["differences"]:
        return
    entries = []
    for i, edit in enumerate(plan["edits"]):
        position, table = next(
            (i, t) for i, t in enumerate(plan["tables"]) if t["target"] == edit["table"]
        )
        seal = fingerprint([result["generation"], i, edit])
        record = next((row for row in expected[position] if _key(table, row) == edit["key"]), None)
        _check(record is not None, "missing_edit")
        record[edit["column"]] = edit["value"]
        proof = {"step": i + 1}
        checks.append(proof)
        for side, db in trials.items():
            source = side.startswith("R")
            _apply(db, table, edit, source)
            if side == "M":
                db.execute("INSERT INTO ledger VALUES (?,?)", (i, seal))
            db.commit()
            proof[side] = _compare(db, plan, expected, result, source=source, side=side, step=i + 1)
        entries.append((i, seal))
        if result["differences"]:
            return
    live.fence()
    if method == "gap":
        query = "SELECT ordinal,seal FROM ledger ORDER BY ordinal LIMIT ?"
        ledger = live.observe(query, (len(entries) - 1,))
    else:
        ledger = live.observe("SELECT ordinal,seal FROM ledger ORDER BY ordinal")
    recovery = result["recovery"] = {
        "method": method,
        "available": len(ledger),
        "required": len(entries),
        "lost": None,
    }
    _check(entries == ledger, "history_gap")
    reverse = method == "reverse"
    if reverse:
        copy = _source_clone(stack, root, restore)
    else:
        copy = _clone(stack, root, server, base, plan)
    for i, _ in ledger:
        edit = plan["edits"][i]
        table = next(t for t in plan["tables"] if t["target"] == edit["table"])
        _apply(copy, table, edit, reverse)
        copy.commit()
    copy.fence()
    _compare(copy, plan, expected, result, source=reverse, side="recovery", step=len(entries))
    if not result["differences"]:
        recovery["lost"] = 0
        recovery["ledger"] = fingerprint([seal for _, seal in ledger])


def _verify(snapshot, rows, plan, result):
    with ExitStack() as stack:
        root = Path(stack.enter_context(TemporaryDirectory())).resolve()
        restore = stack.enter_context(closing(_SQLite(root)))
        snapshot._db.backup(restore.writer)
        restore.writer.execute("PRAGMA trusted_schema=OFF")
        restore.reader.execute("PRAGMA trusted_schema=OFF")
        restore.fence()
        _check(
            restore.observe("PRAGMA integrity_check") == [("ok",)]
            and not restore.observe("PRAGMA foreign_key_check"),
            "restore_failed",
        )
        expected = [
            _project(t, group, "projection") for t, group in zip(plan["tables"], rows, strict=True)
        ]
        _compare(restore, plan, expected, result, source=True, side="restore")
        if result["differences"]:
            return
        server = (
            stack.enter_context(transfer_postgres.server())
            if plan["target"] == "postgres"
            else None
        )
        base = stack.enter_context(closing(server.database() if server else _SQLite(root)))
        _load(base, plan, rows, result)
        _compare(base, plan, expected, result)
        if not result["differences"]:
            _recover(stack, root, server, base, restore, plan, expected, result)


def verify(source, plan, *, confirm=False, digest=None):
    """Reinspect the input and require explicit approval of the exact reviewed digest."""
    import secrets

    _check(confirm is True and type(digest) is str, "approval_required")
    start = time.monotonic_ns()
    result = {
        "schema": "offline-result/v1",
        "digest": digest,
        "generation": secrets.token_hex(16),
        "application": "unverified",
        "checks": [],
        "differences": [],
        "gaps": [],
        "recovery": {},
        "resume_index": None,
    }
    approved = False
    try:
        with _source(source, plan) as (snapshot, rows, proof):
            _check(proof["digest"] == digest, "stale_approval")
            approved = True
            result["rows"] = proof["rows"]
            _verify(snapshot, rows, plan, result)
    except _Gap as exc:
        if not approved:
            raise
        result["gaps"].append(str(exc))
    except (data_readers.ReaderError, sqlite3.Error, ValueError, TypeError, KeyError, OSError):
        if not approved:
            raise ValueError("invalid_transfer") from None
        result["gaps"].append("offline_unavailable")
    result["elapsed_ms"] = (time.monotonic_ns() - start + 999999) // 1000000
    if result["elapsed_ms"] > plan["budget_ms"]:
        result["gaps"].append("budget_exceeded")
    if result["recovery"].get("lost") != 0:
        result["gaps"].append("recovery_unverified")
    result["complete"] = not result["gaps"]
    result["verdict"] = (
        "regression" if result["differences"] else "pass" if result["complete"] else "inconclusive"
    )
    return result
