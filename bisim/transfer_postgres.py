"""Disposable PostgreSQL 17. Local psql pipes, no ports or network interfaces."""

import json
import os
import queue
import re
import secrets
import subprocess
import threading
from contextlib import ExitStack, contextmanager
from types import SimpleNamespace

from .sandbox import _docker
from .source import ConfigurationError

IMAGE = "postgres:17-alpine@sha256:742f40ea20b9ff2ff31db5458d127452988a2164df9e17441e191f3b72252193"
_FLAGS = (
    "--pull=never",
    "--network=none",
    "--read-only",
    "--user=70:70",
    "--cap-drop=ALL",
    "--security-opt=no-new-privileges",
    "--pids-limit=128",
    "--cpus=1",
    "--memory=512m",
    "--log-driver=none",
    "--label=org.bisim.transfer=1",
    "--tmpfs=/var/lib/postgresql/data:rw,size=200m,uid=70,gid=70,mode=0700",
    "--tmpfs=/var/run/postgresql:rw,size=1m,uid=70,gid=70,mode=0700",
    "--env=POSTGRES_PASSWORD_FILE=/proc/sys/kernel/random/uuid",
    *(
        f"--env={case}="
        for name in ("HTTP_PROXY", "HTTPS_PROXY", "FTP_PROXY", "NO_PROXY", "ALL_PROXY")
        for case in (name, name.lower())
    ),
)


def _lines(stream, output):
    try:
        while line := stream.readline(16385):
            if len(line) > 16384:
                break
            output.put_nowait(line.rstrip(b"\r\n"))
    finally:
        output.put_nowait(b"")


class _Session:
    """Only fixed coordinator statements enter this protocol. No project SQL or scripts."""

    def __init__(self, args, role, database="postgres"):
        self.proc = subprocess.Popen(
            [
                "docker",
                *args,
                "psql",
                "-XqAt",
                "-v",
                "ON_ERROR_STOP=1",
                "-U",
                "postgres",
                "-d",
                database,
            ],
            cwd=os.path.dirname(__file__),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        self.lines = queue.Queue()
        threading.Thread(target=_lines, args=(self.proc.stdout, self.lines), daemon=True).start()
        try:
            self.call(f"SET SESSION AUTHORIZATION {role}")
        except BaseException:
            self.close()
            raise

    def close(self):
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=4)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.proc.stdout.close()

    def call(self, statement):
        marker = secrets.token_hex(12)
        command = f"{statement};\n\\echo {marker} :ROW_COUNT\n"
        self.proc.stdin.write(command.encode())
        self.proc.stdin.flush()
        rows = []
        while len(rows) <= 64:
            line = self.lines.get(timeout=8)
            if line.startswith(marker.encode() + b" "):
                return SimpleNamespace(rowcount=int(line.split()[1]), rows=rows)
            if not line:
                break
            rows.append(
                json.loads(line, object_pairs_hook=lambda fields: tuple(v for _, v in fields))
            )
        raise ValueError("offline_unavailable")


def _bind(sql, params):
    from psycopg.sql import Literal

    if ";" in sql or "\\" in sql or sql.count("?") != len(params):
        raise ValueError("invalid_statement")
    fields = sql.split("?")
    return fields[0] + "".join(
        Literal(value).as_string(None) + suffix
        for value, suffix in zip(params, fields[1:], strict=True)
    )


# Compare server-normalized definitions against an independently created contract.
# No OIDs enter the comparison. Work is the only schema for reviewed objects.
_CATALOG = (
    """SELECT nspname,nspowner::regrole,nspacl FROM pg_namespace
       WHERE nspname NOT LIKE 'pg_%' ORDER BY 1""",
    """SELECT defaclrole::regrole,defaclobjtype,defaclacl FROM pg_default_acl ORDER BY 1,2""",
    """SELECT relname,relkind,relowner::regrole,relpersistence,relacl,relrowsecurity,
              relforcerowsecurity,relreplident,reloptions
       FROM pg_class WHERE relnamespace='work'::regnamespace ORDER BY 1""",
    """SELECT c.relname,a.attnum,attname,format_type(atttypid,atttypmod),attnotnull,
              attidentity,attgenerated,attcollation::regcollation,attacl,
              pg_get_expr(d.adbin,d.adrelid)
       FROM pg_class c JOIN pg_attribute a ON a.attrelid=c.oid
       LEFT JOIN pg_attrdef d ON d.adrelid=c.oid AND d.adnum=a.attnum
       WHERE c.relnamespace='work'::regnamespace AND a.attnum>0 AND c.relkind='r'
       ORDER BY 1,2""",
    """SELECT conrelid::regclass::text, conname, convalidated, pg_get_constraintdef(oid)
       FROM pg_constraint WHERE connamespace='work'::regnamespace ORDER BY 1,2""",
    """SELECT pg_get_indexdef(indexrelid),indisvalid,indisready,indislive
       FROM pg_index i JOIN pg_class c ON c.oid=i.indrelid
       WHERE c.relnamespace='work'::regnamespace ORDER BY 1""",
    """SELECT seqrelid::regclass::text,seqtypid::regtype,seqstart,seqincrement,seqmax,
              seqmin,seqcache,seqcycle,pg_get_serial_sequence(d.refobjid::regclass::text,a.attname)
       FROM pg_sequence s JOIN pg_class c ON s.seqrelid=c.oid
       JOIN pg_depend d ON d.classid='pg_class'::regclass AND d.objid=c.oid AND d.deptype='i'
       JOIN pg_attribute a ON a.attrelid=d.refobjid AND a.attnum=d.refobjsubid
       WHERE c.relnamespace='work'::regnamespace ORDER BY 1""",
    """SELECT tgrelid::regclass::text,tgtype,tgenabled,tgfoid::regproc::text,
              CASE WHEN NOT tgisinternal THEN pg_get_triggerdef(t.oid) END
       FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
       WHERE c.relnamespace='work'::regnamespace ORDER BY 1,2,3,4,5""",
    """SELECT count(*) FROM pg_class WHERE relnamespace='public'::regnamespace
       UNION ALL SELECT count(*) FROM pg_proc WHERE pronamespace='work'::regnamespace
       UNION ALL SELECT count(*) FROM pg_type WHERE typnamespace='work'::regnamespace
       UNION ALL SELECT count(*) FROM pg_collation WHERE collnamespace='work'::regnamespace
       UNION ALL SELECT count(*) FROM pg_policy
       UNION ALL SELECT count(*) FROM pg_rewrite WHERE ev_class IN
           (SELECT oid FROM pg_class WHERE relnamespace='work'::regnamespace)
       UNION ALL SELECT count(*) FROM pg_event_trigger
       UNION ALL SELECT count(*) FROM pg_largeobject_metadata
       UNION ALL SELECT count(*) FROM pg_extension""",
)


class _Server:
    """Admin creates disposable databases. Never pass it loader statements."""

    def __init__(self, args):
        self.args = args
        self.admin = _Session(args, "postgres")
        self.contracts = {}

    def database(self, base=None):
        template = "template0"
        if base is not None:
            if not base.fenced or base.server is not self:
                raise ValueError("unverified_generation")
            base.disconnect()
            template = base.name
        name = "trial_" + secrets.token_hex(8)
        self.admin.call(f"CREATE DATABASE {name} OWNER loader TEMPLATE {template}")
        db = _Database(self, name)
        try:
            if base is None:
                db.reconnect()
                db.writer.call(
                    "CREATE SCHEMA work; GRANT USAGE ON SCHEMA work TO observer;"
                    "ALTER DEFAULT PRIVILEGES GRANT SELECT ON TABLES TO observer;"
                    "ALTER DEFAULT PRIVILEGES GRANT SELECT ON SEQUENCES TO observer"
                )
            elif db.catalog() != base.catalog():
                raise ValueError("unverified_generation")
            return db
        except BaseException:
            db.close()
            raise

    def contract(self, statements):
        key = tuple(statements)
        if key not in self.contracts:
            witness = self.database()
            try:
                for statement in key:
                    witness.execute(statement)
                witness.commit()
                self.contracts[key] = witness.catalog()
            finally:
                witness.close()
        return self.contracts[key]

    def close(self):
        self.admin.close()


class _Database:
    def __init__(self, server, name):
        self.server, self.name = server, name
        self.fenced = self.active = False
        self.reader = self.writer = None

    def catalog(self):
        return [self.observe(query) for query in _CATALOG]

    def verify(self, statements, identities):
        if self.active or self.catalog() != self.server.contract(statements):
            raise ValueError("unverified_generation")
        result = []
        for table in identities:
            if not re.fullmatch("[a-z][a-z0-9_]{0,39}", table):
                raise ValueError("invalid_identity")
            value, used = self.observe(f"SELECT last_value,is_called FROM {table}_id_seq")[0]
            maximum = self.observe(f'SELECT MAX(id) FROM "{table}"')[0][0]
            # Rolled-back chunks can legitimately leave gaps in an identity sequence.
            if value + int(used) <= (maximum or 0):
                raise ValueError("unverified_generation")
            result.append((value, used))
        return result

    def execute(self, sql, params=()):
        if self.fenced:
            raise ValueError("writer_unavailable")
        if self.writer is None:
            self.reconnect()
        if not self.active:
            self.writer.call("BEGIN; SET LOCAL search_path TO work")
            self.active = True
        return self.writer.call(_bind(sql, params))

    def observe(self, sql, params=()):
        statement = _bind(sql, params)
        if self.reader is None:
            self.reader = _Session(self.server.args, "observer", self.name)
            self.reader.call("SET search_path TO work; SET default_transaction_read_only TO on")
        return self.reader.call(f"SELECT row_to_json(t) FROM ({statement}) t").rows

    def commit(self):
        if self.active:
            self.writer.call("COMMIT")
            self.active = False

    def rollback(self):
        if self.active:
            self.writer.call("ROLLBACK")
            self.active = False

    def reconnect(self):
        if self.writer:
            self.writer.close()
        self.active = False
        self.writer = _Session(self.server.args, "loader", self.name)

    def fence(self):
        if self.active:
            raise ValueError("uncommitted_write")
        self.fenced = True

    def reopen(self):
        self.fenced = False

    def disconnect(self):
        if self.reader:
            self.reader.close()
            self.reader = None
        if self.writer:
            self.writer.close()
            self.writer = None
        self.active = False

    def close(self):
        self.disconnect()
        self.server.admin.call(f"DROP DATABASE {self.name}")


@contextmanager
def server(*, job=None):
    try:
        import psycopg
    except ImportError:
        raise ValueError("offline_unavailable") from None
    try:
        endpoint = _docker("context", "inspect", "--format", "{{.Endpoints.docker.Host}}")
        if not all(
            e.startswith(("unix:///", "npipe:////./pipe/"))
            for e in (endpoint, os.environ.get("DOCKER_HOST", endpoint))
        ):
            raise ValueError("offline_unavailable")
        host = ("--host", endpoint)
        with ExitStack() as stack:
            flags = []
            if job is not None:
                if not re.fullmatch("[0-9a-f]{32}", job):
                    raise ValueError("invalid_job")
                flags = ["--label", "org.bisim.database=" + job, "--name", "bisim-pg-" + job]
            cid = _docker(
                *host, "run", "-d", "--rm", *_FLAGS, *flags, IMAGE, "-c", "statement_timeout=5000"
            )
            if not re.fullmatch("[0-9a-f]{64}", cid):
                raise ValueError("offline_unavailable")
            stack.callback(_docker, *host, "rm", "--force", cid)
            args = (*host, "exec", "-i", cid)
            # initdb's temporary server never listens on TCP. Wait for the final server.
            _docker(
                *args,
                "sh",
                "-ec",
                "until pg_isready -q -h 127.0.0.1 -U postgres; do sleep 0.2; done",
            )
            _docker(
                *args,
                "psql",
                "-Xq",
                "-v",
                "ON_ERROR_STOP=1",
                "-U",
                "postgres",
                "-c",
                "CREATE ROLE loader; CREATE ROLE observer;",
            )
            runner = _Server(args)
            stack.callback(runner.close)
            yield runner
    except (ConfigurationError, OSError, subprocess.SubprocessError, queue.Empty, psycopg.Error):
        raise ValueError("offline_unavailable") from None
