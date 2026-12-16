"""Optional drivers for isolated loopback servers holding frozen synthetic data."""

import os
import re
from contextlib import closing, contextmanager

from .data_readers import MAX_ROW, ReaderError, Snapshot

# Fixed schema, no inherited search path, user expressions or implicit descendants.
# Include unsupported objects in the schema fingerprint even when not projected.
PG_CATALOG = """
SELECT c.relkind, c.relname, c.relrowsecurity, c.relispartition,
       a.attname, format_type(a.atttypid, a.atttypmod),
       a.attnotnull, a.attgenerated, a.attidentity, coll.collname,
       pg_get_expr(d.adbin, d.adrelid),
       CASE WHEN c.relkind IN ('v','m') THEN pg_get_viewdef(c.oid) END,
       CASE WHEN c.relkind='i' THEN pg_get_indexdef(c.oid) END,
       EXISTS (SELECT FROM pg_inherits WHERE inhparent=c.oid)
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
LEFT JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
LEFT JOIN pg_attrdef d ON d.adrelid=c.oid AND d.adnum=a.attnum
LEFT JOIN pg_collation coll ON coll.oid=a.attcollation
WHERE n.nspname='public'
ORDER BY c.relname, a.attnum LIMIT 4097
"""
PG_RULES = """
SELECT c.relname, k.conname, pg_get_constraintdef(k.oid)
FROM pg_constraint k JOIN pg_class c ON k.conrelid=c.oid
WHERE c.relnamespace='public'::regnamespace
UNION ALL
SELECT c.relname, t.tgname, pg_get_triggerdef(t.oid)
FROM pg_trigger t JOIN pg_class c ON t.tgrelid=c.oid
WHERE c.relnamespace='public'::regnamespace AND NOT t.tgisinternal
ORDER BY 1, 2, 3 LIMIT 4097
"""
MY_CATALOG = """
SELECT t.table_name, t.table_type, t.engine, c.column_name, c.column_type,
       c.column_key, c.extra, c.column_default, c.is_nullable, c.collation_name,
       c.generation_expression
FROM information_schema.tables t
LEFT JOIN information_schema.columns c ON c.table_schema=t.table_schema
    AND c.table_name=t.table_name
WHERE t.table_schema=DATABASE()
ORDER BY t.table_name, c.ordinal_position LIMIT 4097
"""
MY_RULES = """
SELECT table_name, constraint_name, column_name, referenced_table_schema,
       referenced_table_name, referenced_column_name
FROM information_schema.key_column_usage WHERE table_schema=DATABASE()
ORDER BY table_name, constraint_name, ordinal_position LIMIT 4097
"""


class PostgresSnapshot(Snapshot):
    def __init__(self, db, driver):
        super().__init__("postgres", db.info.server_version, driver)
        if db.info.server_version // 10000 != 17:
            raise ReaderError("unsupported_server")
        self._db = db
        self._integers = set()
        db.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
        db.execute("SET LOCAL search_path=pg_catalog")
        db.execute("SET LOCAL row_security=off")
        db.execute("SET LOCAL statement_timeout='30s'")
        db.execute("SET LOCAL lock_timeout='2s'")
        if not db.execute(
            "SELECT NOT rolsuper AND NOT rolbypassrls AND "
            "current_setting('server_encoding')='UTF8' "
            "FROM pg_roles WHERE rolname=current_user"
        ).fetchone()[0]:
            raise ReaderError("reader_denied")
        with db.cursor(name="bisim_schema") as cursor:
            cursor.itersize = 32
            cursor.execute(PG_CATALOG)
            for entry in cursor:
                kind, name, policies, partition, field, datatype, _, generated = entry[:8]
                self.add(entry)
                if kind != "r" or policies or partition or entry[-1] or generated:
                    continue
                # format_type inserts precision before the zone qualifier.
                base = re.sub(r"^timestamp\([0-6]\) ", "timestamp ", datatype or "")
                if base in {
                    "text",
                    "character varying",
                    "smallint",
                    "integer",
                    "bigint",
                    "numeric",
                    "bytea",
                    "boolean",
                    "date",
                    "timestamp with time zone",
                    "timestamp without time zone",
                } or re.fullmatch(r"(?:character varying|numeric)\(\d+(?:,-?\d+)?\)", base):
                    self._tables.setdefault(name, set()).add(field)
                    if datatype in {"integer", "smallint", "bigint"}:
                        self._integers.add((name, field))
        for entry in db.execute(PG_RULES):
            self.add(entry)

    def _scan(self, table, columns):
        # Include a sentinel instead of transferring oversized values. Omitting
        # this row with a predicate would turn a failed read into a false pass.
        size = " + ".join(f'coalesce(octet_length("{c}"::text),0)' for c in columns)
        projection = ", ".join(f'CASE WHEN guard.ok THEN t."{c}" END' for c in columns)
        sql = (
            f'SELECT guard.ok, {projection} FROM ONLY public."{table}" t '
            f"CROSS JOIN LATERAL (SELECT ({size}) <= {MAX_ROW} AS ok) guard"
        )
        with self._db.cursor(name="bisim_projection") as cursor:
            cursor.itersize = 1024 if all((table, c) in self._integers for c in columns) else 32
            cursor.execute(sql)
            for values in cursor:
                if not values[0]:
                    raise ReaderError("reader_limit")
                yield dict(zip(columns, values[1:], strict=True))


class MySQLSnapshot(Snapshot):
    def __init__(self, db, driver):
        super().__init__("mysql", db.get_server_info(), driver)
        if not db.get_server_info().startswith("8.4."):
            raise ReaderError("unsupported_server")
        self._db = db
        with db.cursor() as cursor:
            cursor.execute("SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            cursor.execute("SET SESSION max_execution_time=30000")
            cursor.execute("SET SESSION lock_wait_timeout=2")
            cursor.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
            cursor.execute(MY_CATALOG)
            for entry in cursor:
                name, kind, engine, field = entry[:4]
                self.add(entry)
                datatype = entry[4].split("(")[0] if entry[4] else ""
                if (
                    kind == "BASE TABLE"
                    and engine == "InnoDB"
                    and not entry[-1]
                    and datatype
                    in {
                        "int",
                        "smallint",
                        "bigint",
                        "tinyint",
                        "mediumint",
                        "decimal",
                        "varchar",
                        "text",
                        "varbinary",
                        "blob",
                        "tinytext",
                        "tinyblob",
                    }
                ):
                    self._tables.setdefault(name, set()).add(field)
            cursor.execute(MY_RULES)
            for entry in cursor:
                self.add(entry)

    def _scan(self, table, columns):
        projection = ", ".join(f"`{column}`" for column in columns)
        with self._db.cursor() as cursor:
            cursor.execute(f"SELECT {projection} FROM `{table}`")
            for values in cursor:
                yield dict(zip(columns, values, strict=True))


class MongoSnapshot(Snapshot):
    def __init__(self, db, session, driver):
        from bson.json_util import CANONICAL_JSON_OPTIONS, dumps

        super().__init__("mongodb", db.client.server_info()["version"], driver)
        if not self._metadata["version"].startswith("8.0.") or not db.client.admin.command(
            "hello"
        ).get("setName"):
            raise ReaderError("unsupported_server")
        self._db = db
        self._session = session
        for collection in db.list_collections():
            metadata = {"collection": collection}
            name = collection["name"]
            if collection["type"] == "collection" and not name.startswith("system."):
                metadata["indexes"] = db[name].index_information()
                self._tables[name] = None  # Schemaless. Missing fields stay absent.
            self.add(dumps(metadata, json_options=CANONICAL_JSON_OPTIONS))
        self._metadata["objects"].sort()

    def _scan(self, table, columns):
        from bson import Binary, Decimal128, Int64

        def native(value):
            if isinstance(value, Decimal128):
                return value.to_decimal()
            if isinstance(value, Int64):
                return int(value)
            if isinstance(value, Binary):
                raise ReaderError("unsupported_binary_subtype")
            if isinstance(value, list):
                return [native(item) for item in value]
            return value

        projection = {field: 1 for field in columns}
        projection.setdefault("_id", 0)
        with self._db[table].find(
            {}, projection=projection, session=self._session, batch_size=512, max_time_ms=120000
        ) as cursor:
            for record in cursor:
                yield {k: native(v) for k, v in record.items()}


@contextmanager
def server(profile, config):
    if profile == "postgres":
        import psycopg

        # libpq recognizes environment-supplied connection services and options.
        if any(key.startswith("PG") for key in os.environ):
            raise ReaderError("ambient_connection_denied")
        config["dbname"] = config.pop("database")
        with closing(
            psycopg.connect(
                **config,
                autocommit=True,
                connect_timeout=3,
                hostaddr="127.0.0.1",
                sslmode="disable",
                gssencmode="disable",
            )
        ) as db:
            yield PostgresSnapshot(db, psycopg.__version__)
    elif profile == "mysql":
        import pymysql

        with closing(
            pymysql.connect(
                **config,
                charset="utf8mb4",
                connect_timeout=3,
                read_timeout=30,
                write_timeout=3,
                local_infile=False,
                cursorclass=pymysql.cursors.SSCursor,
            )
        ) as db:
            yield MySQLSnapshot(db, pymysql.VERSION_STRING)
    else:
        import pymongo

        name = config.pop("database")
        config["username"] = config.pop("user")
        with (
            pymongo.MongoClient(
                **config,
                authSource=name,
                directConnection=True,
                retryWrites=False,
                serverSelectionTimeoutMS=3000,
                timeoutMS=30000,
                tz_aware=True,
            ) as client,
            client.start_session(snapshot=True) as session,
        ):
            yield MongoSnapshot(client[name], session, pymongo.version)
