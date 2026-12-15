"""Disposable PostgreSQL 17. Two local psql pipes, no ports or network interfaces."""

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

    def __init__(self, args, role):
        self.proc = subprocess.Popen(
            ["docker", *args, "psql", "-XqAt", "-v", "ON_ERROR_STOP=1", "-U", "postgres"],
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


class _Server:
    """Share one writer between sequential trials. Every clone has a distinct schema."""

    def __init__(self, args):
        self.args = args
        self.writer = None
        self.reader = _Session(args, "observer")
        self.active = None

    def reconnect(self):
        if self.writer:
            self.writer.close()
        self.active = None
        self.writer = _Session(self.args, "loader")

    def database(self):
        if self.active:
            raise ValueError("uncommitted_write")
        name = "trial_" + secrets.token_hex(8)
        self.writer.call(f"CREATE SCHEMA {name}; GRANT USAGE ON SCHEMA {name} TO observer")
        return _Database(self, name)

    def close(self):
        self.reader.close()
        if self.writer:
            self.writer.close()


class _Database:
    def __init__(self, server, name):
        self.server, self.name, self.fenced = server, name, False

    def execute(self, sql, params=()):
        if self.fenced or self.server.active not in (None, self):
            raise ValueError("writer_unavailable")
        if not self.server.active:
            self.server.writer.call(f"BEGIN; SET LOCAL search_path TO {self.name}")
            self.server.active = self
        return self.server.writer.call(_bind(sql, params))

    def observe(self, sql, params=()):
        statement = _bind(sql, params)
        return self.server.reader.call(
            f"SET search_path TO {self.name}; SELECT row_to_json(t) FROM ({statement}) t"
        ).rows

    def commit(self):
        if self.server.active is self:
            self.server.writer.call("COMMIT")
            self.server.active = None

    def rollback(self):
        if self.server.active is self:
            self.server.writer.call("ROLLBACK")
            self.server.active = None

    def reconnect(self):
        self.server.reconnect()

    def restore_from(self, base):
        if not base.fenced or base.server is not self.server:
            raise ValueError("unverified_generation")
        self.execute(f"INSERT INTO branches SELECT * FROM {base.name}.branches")
        for table in ("loans", "history"):
            self.execute(
                f"INSERT INTO {table} OVERRIDING SYSTEM VALUE SELECT * FROM {base.name}.{table}"
            )
            # Rollback can consume sequence values even when its rows disappear.
            self.execute(
                f"SELECT setval('{table}_id_seq', last_value, is_called) "
                f"FROM {base.name}.{table}_id_seq"
            )
        self.commit()

    def fence(self):
        if self.server.active is self:
            raise ValueError("uncommitted_write")
        self.fenced = True

    def reopen(self):
        self.fenced = False

    def close(self):
        self.rollback()


@contextmanager
def server():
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
            cid = _docker(
                *host, "run", "-d", "--rm", *_FLAGS, IMAGE, "-c", "statement_timeout=5000"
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
                "CREATE ROLE loader; CREATE ROLE observer;"
                "GRANT CREATE ON DATABASE postgres TO loader;"
                "ALTER DEFAULT PRIVILEGES FOR ROLE loader GRANT SELECT ON TABLES TO observer",
            )
            runner = _Server(args)
            stack.callback(runner.close)
            runner.reconnect()
            yield runner
    except (ConfigurationError, OSError, subprocess.SubprocessError, queue.Empty, psycopg.Error):
        raise ValueError("offline_unavailable") from None
