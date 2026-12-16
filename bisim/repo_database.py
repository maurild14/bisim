"""Application-bound PostgreSQL generations, independently seeded and observed."""

import secrets
from contextlib import ExitStack, closing, contextmanager

from . import repo_transfer as transfer
from . import transfer_postgres as postgres
from .repo_store import digest, require


def check_readers(readers, plan):
    tables = {table["target"]: table for table in plan["tables"]}
    require(readers and set(tables) == {r["table"] for r in readers}, "unobserved_table")
    for r in readers:
        table = tables[r["table"]]
        require(
            r["kind"] == "postgres"
            and set(r["columns"]) == table["columns"].keys()
            and r["identity"] == table["key"]
            and set(r["order"]) <= set(r["columns"])
            and r["order"]
            and all(table["columns"][k] == "boolean" for k in r["booleans"]),
            "invalid_projection",
        )
        for field in r["columns"]:
            transfer._identifier(field)


class Cut:
    def __init__(self, db, readers):
        self.db = db
        self.readers = readers
        self.seen = []
        self.history = []

    def read(self):
        # No per-table snapshots. The independent observer sees the same
        # committed generation and event journal through one MVCC snapshot.
        db = self.db
        db.reader.call("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
        try:
            result = {}
            for reader in self.readers:
                names = transfer._names(reader["columns"])
                table = transfer._identifier(reader["table"])
                order = transfer._names(reader["order"])
                rows = db.observe(f"SELECT {names} FROM {table} ORDER BY {order} LIMIT 49")
                require(len(rows) <= 48, "row_limit")
                indexes = [
                    reader["columns"].index(field)
                    for field in reader["identity"] or reader["order"]
                ]
                identities = [tuple(row[i] for i in indexes) for row in rows]
                require(
                    len(set(identities)) == len(rows)
                    and all(v not in (None, "") for key in identities for v in key),
                    "ambiguous_identity",
                )
                result[reader["id"]] = [list(row) for row in rows]
            observed = db.observe(
                "SELECT ordinal,relation,action,prior::text,current_row::text "
                "FROM observed_changes ORDER BY ordinal LIMIT 61"
            )
            require(
                len(observed) <= 60 and observed[: len(self.seen)] == self.seen, "journal_drift"
            )
            import json

            columns = {reader["table"]: reader["columns"] for reader in self.readers}

            def project(name, raw):
                if raw is None:
                    return None
                row = json.loads(raw)
                return [row[key] for key in columns[name]]

            self.history.append(
                [
                    [seq, name, action, project(name, old), project(name, new)]
                    for seq, name, action, old, new in observed[len(self.seen) :]
                ]
            )
            self.seen = observed
            return result
        finally:
            db.reader.call("ROLLBACK")


def attach(server, db, plan):
    password = secrets.token_hex(24)
    with closing(postgres._Session(server.args, "postgres", db.name)) as admin:
        admin.call(f"CREATE ROLE app LOGIN PASSWORD '{password}' CONNECTION LIMIT 8")
        admin.call("ALTER ROLE app SET search_path TO work")
        admin.call("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        admin.call("GRANT USAGE ON SCHEMA work TO app")
        admin.call(
            "CREATE TABLE work.observed_changes(ordinal bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,relation text NOT NULL,action text NOT NULL,prior jsonb,current_row jsonb)"
        )
        admin.call("GRANT SELECT ON work.observed_changes TO observer")
        admin.call("""CREATE FUNCTION work.record_change() RETURNS trigger
            LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $body$
            BEGIN
              INSERT INTO work.observed_changes(relation, action, prior, current_row)
              VALUES(TG_TABLE_NAME,TG_OP,CASE WHEN TG_OP <> 'INSERT' THEN to_jsonb(OLD) END,
                     CASE WHEN TG_OP <> 'DELETE' THEN to_jsonb(NEW) END);
              RETURN NULL;
            END $body$""")
        admin.call("REVOKE ALL ON FUNCTION work.record_change() FROM PUBLIC")
        for table in plan["tables"]:
            name = transfer._identifier(table["target"])
            admin.call(f"GRANT SELECT, INSERT, UPDATE, DELETE ON work.{name} TO app")
            admin.call(
                f"CREATE TRIGGER observe_change AFTER INSERT OR UPDATE OR DELETE ON work.{name} FOR EACH ROW EXECUTE FUNCTION work.record_change()"
            )
    return f"postgresql://app:{password}@127.0.0.1:5432/{db.name}?sslmode=disable"


@contextmanager
def generation(job, role, readers, material, *, root=None):
    require(role in ("T", "M") and material, "approved_transfer_required")
    plan = material["plan"]
    transfer._validate(plan)
    require(plan["target"] == "postgres", "postgres_required")
    rows = material["rows"]
    check_readers(readers, plan)
    require(
        transfer.fingerprint(rows) == material["proof"]["boundary"]
        and transfer.fingerprint(plan) == material["proof"]["plan"]
        and material["proof"]["image"] == postgres.IMAGE,
        "transfer_drift",
    )
    expected = [
        transfer._project(t, r, "projection") for t, r in zip(plan["tables"], rows, strict=True)
    ]
    with ExitStack() as stack:
        server = stack.enter_context(postgres.server(job=job))
        if role == "M":
            base = stack.enter_context(closing(server.database()))
            report = {
                "generation": job,
                "digest": material["proof"]["digest"],
                "resume_index": None,
                "differences": [],
            }
            transfer._load(base, plan, rows, report, installation=root)
            transfer._compare(base, plan, expected, report)
            require(not report["differences"], "reconciliation_failed")
            db = transfer._clone(stack, None, server, base, plan)
        else:
            db = transfer._control(stack, None, server, plan, expected, installation=root)
        peer = {"name": "bisim-pg-" + job, "dsn": attach(server, db, plan)}
        observer = Cut(db, readers)
        yield peer, observer


def journal(report):
    return {
        "count": len(report.seen),
        "steps": report.history,
        "digest": digest([list(row) for row in report.seen]),
    }
